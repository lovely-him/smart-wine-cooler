"""镜头几何：先去畸变，再按安装方向旋转，最后换到柜面的正视方向。

去畸变是从「理想图」反查「畸变图」的位置，所以不需要迭代求解：
输出像素 → 正视方向 → 转回相机方向 → 等距投影落点 → 源坐标。

透视必须在畸变之后：畸变的圆心是光轴，而透视会把光轴挪出画面中心。
但反查时两步可以合成一次重采样——旋转只是换参照系，不改变射线与光轴的夹角。

超广角镜头矫正后视野必然变窄：针孔投影 r = f·tanθ 在 θ 接近 90° 时发散，
源图边缘的方向在矫正后会被推到极远处，永远塞不进一张固定尺寸的图里。
所以输出只覆盖源图中间一块，看哪一块由 pan 决定。

pan 的可移动范围按一块 4 倍于采集分辨率的画布算：画布保持源图的宽高比，
四角会露出黑边——那本来就没拍到，黑边就是在告诉你「这里没内容」。
"""

import numpy as np
from PIL import Image

from server.platform.layers import CANVAS_SCALE, MAX_FOV

ROWS_PER_BLOCK = 128


def _checked_fov(fov):
    value = float(fov or 0)
    if value < 0 or value > MAX_FOV:
        raise ValueError(f"视角必须在 0–{MAX_FOV:.0f} 度之间，实际 {value}")
    return value


def focal(width, height, fov):
    """由对角线视角算焦距（像素）。"""
    return (float(np.hypot(width, height)) / 2.0) / (float(np.radians(fov)) / 2.0)


def tilt_matrix(pitch, yaw, roll):
    """三个角合成「正视系 → 相机系」的旋转；全为 0 时返回 None。

    正值含义：俯仰是抬头，偏航是镜筒朝右，滚转是画面向右倒。
    """
    p, y, r = float(pitch or 0), float(yaw or 0), float(roll or 0)
    if not (p or y or r):
        return None
    p, y, r = np.radians(p), np.radians(y), np.radians(r)
    rx = np.array(
        [[1.0, 0.0, 0.0], [0.0, np.cos(p), -np.sin(p)], [0.0, np.sin(p), np.cos(p)]],
        dtype=np.float32,
    )
    ry = np.array(
        [[np.cos(y), 0.0, np.sin(y)], [0.0, 1.0, 0.0], [-np.sin(y), 0.0, np.cos(y)]],
        dtype=np.float32,
    )
    rz = np.array(
        [[np.cos(r), -np.sin(r), 0.0], [np.sin(r), np.cos(r), 0.0], [0.0, 0.0, 1.0]],
        dtype=np.float32,
    )
    return rz @ ry @ rx


def _to_camera(x, y, rot):
    """正视系方向 → 相机系方向，结果仍落在 z=1 平面上。"""
    e0 = rot[0, 0] * x + rot[0, 1] * y + rot[0, 2]
    e1 = rot[1, 0] * x + rot[1, 1] * y + rot[1, 2]
    e2 = rot[2, 0] * x + rot[2, 1] * y + rot[2, 2]
    return e0 / e2, e1 / e2


def theta_at(theta_d, coeffs):
    """由等距投影的角解出真实入射角；系数全 0 时两者相等。"""
    k1, k2, k3, k4 = coeffs
    if not (k1 or k2 or k3 or k4):
        return theta_d
    theta = float(theta_d)
    for _ in range(24):
        t2 = theta * theta
        value = theta * (1.0 + k1 * t2 + k2 * t2**2 + k3 * t2**3 + k4 * t2**4) - theta_d
        slope = 1.0 + 3.0 * k1 * t2 + 5.0 * k2 * t2**2 + 7.0 * k3 * t2**3 + 9.0 * k4 * t2**4
        if abs(slope) < 1e-9:
            break
        theta -= value / slope
    return theta


def _frontal(dx, dy, f, coeffs, matrix):
    """源图坐标（相对中心）→ 正视图坐标；落在正视图平面之后返回 None。"""
    radius = float(np.hypot(dx, dy))
    theta = theta_at(radius / f, coeffs) if radius > 1e-9 else 0.0
    scale = float(np.tan(theta)) / radius if radius > 1e-9 else 0.0
    e = matrix @ np.array([dx * scale, dy * scale, 1.0])
    if not np.isfinite(e[2]) or e[2] <= 1e-9:
        return None
    return float(f * e[0] / e[2]), float(f * e[1] / e[2])


def canvas_offset(width, height, fov, coeffs, pitch, yaw, roll):
    """画布窗口往哪偏：源图四条边中点投到正视图后的包围盒中心。

    取四边中点而不是四角：四角最容易顶到地平线，拿它算包围盒会把画布甩飞。
    """
    matrix = tilt_matrix(pitch, yaw, roll)
    if matrix is None or not fov:
        return 0.0, 0.0
    matrix = matrix.astype(np.float64)
    f = focal(width, height, fov)
    half_w, half_h = width / 2.0, height / 2.0
    anchors = ((0.0, -half_h), (0.0, half_h), (-half_w, 0.0), (half_w, 0.0))
    points = [p for p in (_frontal(x, y, f, coeffs, matrix) for x, y in anchors) if p]
    if len(points) < 2:
        return 0.0, 0.0
    us = [p[0] for p in points]
    vs = [p[1] for p in points]
    return (min(us) + max(us)) / 2.0, (min(vs) + max(vs)) / 2.0


def from_canvas(points, width, height, fov, coeffs, pitch, yaw, roll):
    """画布像素（左上角为原点）→ 正视图坐标。"""
    offset_x, offset_y = canvas_offset(width, height, fov, coeffs, pitch, yaw, roll)
    half_w = width * CANVAS_SCALE / 2.0
    half_h = height * CANVAS_SCALE / 2.0
    return [
        (float(x) - half_w + offset_x, float(y) - half_h + offset_y) for x, y in points
    ]


def undistort(
    img,
    fov,
    k1=0.0,
    k2=0.0,
    k3=0.0,
    k4=0.0,
    pan_x=0.0,
    pan_y=0.0,
    scale=1.0,
    pitch=0.0,
    yaw=0.0,
    roll=0.0,
    size=None,
):
    """把等距投影的广角画面拉成针孔投影，再换到柜面的正视方向。

    `size` 是输出尺寸，默认与输入相同。取景框的宽 = 输出宽 × `scale`，高 = 输出高
    × `scale`——框的比例天然等于输出的比例，所以输出比例可以随便选，图不会被拉伸。

    `fov` 为 0 表示不做矫正，取景框照常工作：框里就是源图上一块原样的矩形。
    `scale` 1 表示输出像素按画布坐标一格一格走，即不额外放大。上限是框铺满画布，
    由调用方保证。
    """
    width, height = img.size
    out_w, out_h = size or (width, height)
    fov = _checked_fov(fov)
    scale = float(scale or 0)
    if scale <= 0:
        scale = 1.0
    matrix = tilt_matrix(pitch, yaw, roll) if fov else None
    if (
        not fov
        and (out_w, out_h) == (width, height)
        and scale == 1.0
        and not pan_x
        and not pan_y
    ):
        return img

    src = np.asarray(img.convert("RGB"))
    canvas_w = width * CANVAS_SCALE
    canvas_h = height * CANVAS_SCALE
    span_w = float(out_w) * scale
    span_h = float(out_h) * scale
    offset_x, offset_y = canvas_offset(
        width, height, fov, (k1, k2, k3, k4), pitch, yaw, roll
    )
    warped = _warp(
        src,
        focal(width, height, fov) if fov else None,
        (k1, k2, k3, k4),
        (
            offset_x + float(pan_x) * max(0.0, canvas_w - span_w) / 2.0,
            offset_y + float(pan_y) * max(0.0, canvas_h - span_h) / 2.0,
        ),
        span_w,
        out_w,
        out_h,
        None if matrix is None else np.linalg.inv(matrix).astype(np.float32),
    )
    return _to_image(warped)


def overview(
    img,
    fov,
    k1=0.0,
    k2=0.0,
    k3=0.0,
    k4=0.0,
    pitch=0.0,
    yaw=0.0,
    roll=0.0,
    divisor=1,
):
    """完整矫正画布：坐标系恒为源图的 CANVAS_SCALE 倍，出图分辨率按 `divisor` 降。

    标定点线的坐标就是这个坐标系里的像素，与 `divisor` 无关——它只决定出图多细：
    `divisor` 为 1 时边长是源图的 4 倍，为 4 时就是源图本身。
    预览不需要 4 倍分辨率（前端按 CSS 尺寸拉伸显示），所以由调用方按需降。
    """
    fov = _checked_fov(fov)
    width, height = img.size
    divisor = max(1, int(divisor))
    out_w = max(1, int(width * CANVAS_SCALE / divisor))
    out_h = max(1, int(height * CANVAS_SCALE / divisor))

    if not fov:
        canvas = np.zeros((out_h, out_w, 3), dtype=np.uint8)
        box_w = max(1, round(width / divisor))
        box_h = max(1, round(height / divisor))
        thumb = img.convert("RGB")
        if thumb.size != (box_w, box_h):
            thumb = thumb.resize((box_w, box_h))
        top = (out_h - box_h) // 2
        left = (out_w - box_w) // 2
        canvas[top : top + box_h, left : left + box_w] = np.asarray(thumb)
        return _to_image(canvas)

    matrix = tilt_matrix(pitch, yaw, roll)
    offset_x, offset_y = canvas_offset(
        width, height, fov, (k1, k2, k3, k4), pitch, yaw, roll
    )
    src = np.asarray(img.convert("RGB"))
    return _to_image(
        _warp(
            src,
            focal(width, height, fov),
            (k1, k2, k3, k4),
            (offset_x, offset_y),
            float(width) * CANVAS_SCALE,
            out_w,
            out_h,
            None if matrix is None else np.linalg.inv(matrix).astype(np.float32),
        )
    )


def _warp(src, f, coeffs, center, span_w, out_w, out_h, rot=None):
    """把源图重采样成 out_w×out_h。

    `center` 是输出中心在源图坐标系里相对画面中心的偏移，
    `span_w` 是输出宽度覆盖源图多少像素——两者一起决定「看哪、看多大」。
    `f` 为空表示不做投影换算（视角填 0），框就是源图上原样的一块矩形。
    `rot` 是「正视系 → 相机系」的逆旋转（行向量按 np.float32 算）。
    """
    k1, k2, k3, k4 = coeffs
    cx, cy = src.shape[1] / 2.0, src.shape[0] / 2.0
    step = span_w / out_w
    xs = (np.arange(out_w, dtype=np.float32) - out_w / 2.0) * step + center[0]
    ys = (np.arange(out_h, dtype=np.float32) - out_h / 2.0) * step + center[1]
    out = np.zeros((out_h, out_w, src.shape[2]), dtype=np.uint8)

    for start in range(0, out_h, ROWS_PER_BLOCK):
        stop = min(start + ROWS_PER_BLOCK, out_h)
        map_x = cx + xs[None, :]
        map_y = cy + ys[start:stop, None]
        if f:
            x = xs[None, :] / np.float32(f)
            y = ys[start:stop, None] / np.float32(f)
            if rot is not None:
                x, y = _to_camera(x, y, rot)
            r = np.hypot(x, y)
            theta = np.arctan(r)
            t2 = theta * theta
            theta_d = theta * (1.0 + k1 * t2 + k2 * t2**2 + k3 * t2**3 + k4 * t2**4)
            shrink = np.where(r > 1e-6, theta_d / np.maximum(r, 1e-6), 1.0)
            map_x = cx + x * np.float32(f) * shrink
            map_y = cy + y * np.float32(f) * shrink
        out[start:stop] = np.clip(_sample(src, map_x, map_y), 0, 255).astype(np.uint8)
    return out


def _sample(src, map_x, map_y):
    """双线性重采样；落到源图外面的像素取黑。

    `src` 保持原图的 uint8：整图转 float32 是白拷一份（3840×3104 就要 143MB），
    真正需要浮点运算的只有每块采样到的那一小片。
    """
    height, width = src.shape[:2]
    x0 = np.floor(map_x).astype(np.int32)
    y0 = np.floor(map_y).astype(np.int32)
    fx = (map_x - x0)[..., None]
    fy = (map_y - y0)[..., None]

    inside = (x0 >= 0) & (y0 >= 0) & (x0 + 1 < width) & (y0 + 1 < height)
    x0 = np.clip(x0, 0, width - 2)
    y0 = np.clip(y0, 0, height - 2)
    x1 = x0 + 1
    y1 = y0 + 1

    top = src[y0, x0].astype(np.float32) * (1.0 - fx) + src[y0, x1].astype(np.float32) * fx
    bottom = src[y1, x0].astype(np.float32) * (1.0 - fx) + src[y1, x1].astype(np.float32) * fx
    blended = top * (1.0 - fy) + bottom * fy
    return blended * inside[..., None]


def _to_image(arr):
    return Image.fromarray(arr, "RGB")


def canvas_bytes(width, height, divisor=1):
    """画一幅画布要多少字节：宽高各放大 CANVAS_SCALE 倍的 RGB，按 `divisor` 缩。"""
    divisor = max(1, int(divisor))
    return int(width * CANVAS_SCALE / divisor) * int(height * CANVAS_SCALE / divisor) * 3


MIRROR_TRANSPOSE = {
    "vertical": Image.Transpose.FLIP_TOP_BOTTOM,
    "horizontal": Image.Transpose.FLIP_LEFT_RIGHT,
}


def orient(img, cfg):
    """按采集配置摆正画面：先镜像，再转安装方向。

    链的顺序定死在这里，观察与预览都调这一个函数——两边各写一遍迟早会不一致。
    """
    mirror = str(cfg.get("mirror") or "none")
    if mirror == "both":
        # 上下 + 左右两次翻转等价于转 180°，分两步写是为了让组合结果精确可预期
        img = img.transpose(MIRROR_TRANSPOSE["vertical"])
        img = img.transpose(MIRROR_TRANSPOSE["horizontal"])
    elif mirror in MIRROR_TRANSPOSE:
        img = img.transpose(MIRROR_TRANSPOSE[mirror])

    rotate = int(cfg.get("rotate") or 0)
    if rotate:
        img = img.rotate(rotate, expand=True)
    return img


def fix(img, cfg):
    """按采集配置先摆正画面（镜像 + 安装方向），再纠正镜头畸变。

    两步互不知道对方：畸变径向对称，镜像与旋转都绕中心，可交换。
    所以取景框的位置天然就是最终画面的方向，不需要任何坐标换算。
    """
    img = orient(img, cfg)
    rotate = int(cfg.get("rotate") or 0)

    out_w = int(cfg.get("out_w") or 0)
    out_h = int(cfg.get("out_h") or 0)
    if out_w > 0 and out_h > 0 and rotate % 180:
        out_w, out_h = out_h, out_w
    size = (out_w, out_h) if out_w > 0 and out_h > 0 else None
    return undistort(
        img,
        cfg.get("fov") or 0,
        cfg.get("k1") or 0,
        cfg.get("k2") or 0,
        cfg.get("k3") or 0,
        cfg.get("k4") or 0,
        cfg.get("pan_x") or 0,
        cfg.get("pan_y") or 0,
        cfg.get("scale") or 1,
        cfg.get("pitch") or 0,
        cfg.get("yaw") or 0,
        cfg.get("roll") or 0,
        size=size,
    )
