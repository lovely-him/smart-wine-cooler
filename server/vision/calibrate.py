"""直线标定：从用户点的几条平行线反解镜头参数。

真实世界里共线、且互相平行的东西，去畸变之后必须还是共线、且平行。
这两条约束都免疫「摄像头没正对柜内」带来的透视——平行的直线在透视下仍然平行，
只有畸变才会让它们各自弯曲。用矩形反而解不出来：单张图的四边形里，
畸变和透视混在一起分不开。

点是在「矫正后画面」上点的，所以先用当前参数反算回原图坐标，
再拿候选参数去优化。参数只有一到两个，网格搜索足够，不需要额外的优化库。

同一个模块还管透视标定：从用户描的四边形反解俯仰、偏航、滚转三个角度。
那三个角没有闭式解——要「转完之后是矩形」这个条件，所以只能迭代。
"""

import math

import numpy as np

from server.platform.layers import MAX_PITCH, MAX_ROLL, MAX_YAW

from .lens import focal, theta_at, tilt_matrix

PARALLEL_WEIGHT = 1000.0
MAX_SAMPLES = 12
TILT_STEPS = (8.0, 2.0, 0.5, 0.1)
TILT_SEEDS = (-60.0, -35.0, -15.0, 0.0, 15.0, 35.0, 60.0)
TILT_LIMITS = (MAX_PITCH, MAX_YAW, MAX_ROLL)


def to_source(u, v, width, height, fov, k1):
    """矫正画面坐标（相对画面中心）→ 原图坐标。"""
    f = focal(width, height, fov)
    cx, cy = width / 2.0, height / 2.0
    r = math.hypot(u, v) / f
    if r < 1e-9:
        return cx, cy
    theta = math.atan(r)
    theta_d = theta * (1.0 + k1 * theta * theta)
    scale = theta_d / r
    return cx + u * scale, cy + v * scale


def to_screen(x, y, width, height, fov, k1):
    """原图坐标 → 矫正画面坐标（相对画面中心）。"""
    f = focal(width, height, fov)
    cx, cy = width / 2.0, height / 2.0
    dx, dy = x - cx, y - cy
    theta_d = math.hypot(dx, dy) / f
    if theta_d < 1e-9:
        return 0.0, 0.0
    theta = theta_at(theta_d, (k1, 0.0, 0.0, 0.0))
    r = math.tan(theta)
    if not math.isfinite(r) or r <= 0:
        return 0.0, 0.0
    scale = r / theta_d
    return dx * scale, dy * scale


def canvas_to_source(u, v, width, height, fov, k1):
    """画布坐标 → 原图坐标。视角 0 时画布就是原图，只差一个平移。"""
    if not fov:
        return width / 2.0 + u, height / 2.0 + v
    return to_source(u, v, width, height, fov, k1)


def fit_line(points):
    """最小二乘主方向，返回 (方向角, 平均残差)。"""
    count = len(points)
    mx = sum(p[0] for p in points) / count
    my = sum(p[1] for p in points) / count
    sxx = sum((p[0] - mx) ** 2 for p in points)
    syy = sum((p[1] - my) ** 2 for p in points)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in points)
    angle = 0.5 * math.atan2(2.0 * sxy, sxx - syy)
    nx, ny = -math.sin(angle), math.cos(angle)
    err = sum(((p[0] - mx) * nx + (p[1] - my) * ny) ** 2 for p in points)
    return angle, err / count


def align_angle(angle):
    """把方向角折算到 [-π/2, π/2)，免得同一条线因为首尾顺序不同被判成反向。"""
    while angle >= math.pi / 2:
        angle -= math.pi
    while angle < -math.pi / 2:
        angle += math.pi
    return angle


def _score(sources, width, height, fov, k1):
    angles = []
    total = 0.0
    for points in sources:
        mapped = [to_screen(x, y, width, height, fov, k1) for x, y in points]
        angle, err = fit_line(mapped)
        angles.append(align_angle(angle))
        total += err
    if len(angles) > 1:
        mean = sum(angles) / len(angles)
        total += PARALLEL_WEIGHT * sum((a - mean) ** 2 for a in angles)
    return total


def _range(start, stop, step):
    count = int(round((stop - start) / step))
    return [start + index * step for index in range(count + 1)]


def _downsample(points):
    if len(points) <= MAX_SAMPLES:
        return points
    stride = len(points) / MAX_SAMPLES
    return [points[int(index * stride)] for index in range(MAX_SAMPLES)]


def solve(lines, width, height, current_fov, current_k1=0.0):
    """lines 是矫正画面上的点（像素，原点在画面中心）。

    返回 (fov, k1, residual, per_line)。
    """
    usable = [_downsample(line) for line in lines if len(line) >= 4]
    if not usable:
        raise ValueError("至少要有一条线，且每条线至少 4 个点")

    base_fov = float(current_fov or 0)
    base_k1 = float(current_k1 or 0)
    sources = [
        [canvas_to_source(u, v, width, height, base_fov, base_k1) for u, v in line]
        for line in usable
    ]

    single = len(sources) < 2
    best = None
    for fov in _range(100.0, 180.0, 1.0):
        for k1 in [0.0] if single else _range(-0.5, 0.5, 0.05):
            score = _score(sources, width, height, fov, k1)
            if best is None or score < best[0]:
                best = (score, fov, k1)

    _, coarse_fov, coarse_k1 = best
    best = None
    fov_lo, fov_hi = max(100.0, coarse_fov - 2.0), min(180.0, coarse_fov + 2.0)
    k1_lo, k1_hi = max(-0.5, coarse_k1 - 0.1), min(0.5, coarse_k1 + 0.1)
    for fov in _range(fov_lo, fov_hi, 0.1):
        for k1 in [0.0] if single else _range(k1_lo, k1_hi, 0.005):
            score = _score(sources, width, height, fov, k1)
            if best is None or score < best[0]:
                best = (score, fov, k1)

    _, final_fov, final_k1 = best
    per_line = []
    for points in sources:
        mapped = [to_screen(x, y, width, height, final_fov, final_k1) for x, y in points]
        per_line.append(round(math.sqrt(fit_line(mapped)[1]), 3))

    residual = sum(per_line) / len(per_line)
    return {
        "fov": round(final_fov, 1),
        "k1": round(final_k1, 3),
        "residual": round(residual, 2),
        "perLine": per_line,
    }


def order_quad(points):
    """四个角排成左上 → 右上 → 右下 → 左下，与点击顺序无关。"""
    center_x = sum(point[0] for point in points) / 4.0
    center_y = sum(point[1] for point in points) / 4.0
    keyed = []
    for x, y in points:
        angle = math.atan2(y - center_y, x - center_x)
        keyed.append((angle if angle >= 0 else angle + 2.0 * math.pi, x, y))
    keyed.sort()
    ordered = [(x, y) for _, x, y in keyed]
    start = min(range(4), key=lambda index: ordered[index][0] + ordered[index][1])
    return ordered[start:] + ordered[:start]


def _rotation(angles):
    matrix = tilt_matrix(*angles)
    return np.eye(3) if matrix is None else matrix.astype(np.float64)


def _clamp(index, value):
    limit = TILT_LIMITS[index]
    return max(-limit, min(limit, value))


def _rectify(rays, angles):
    matrix = _rotation(angles)
    corners = []
    for ray in rays:
        e = matrix @ ray
        if not np.isfinite(e[2]) or abs(e[2]) < 1e-9:
            return None
        corners.append((e[0] / e[2], e[1] / e[2]))
    return corners


def _rect_cost(rays, angles):
    q = _rectify(rays, angles)
    if q is None:
        return float("inf")
    return (
        (q[0][1] - q[1][1]) ** 2
        + (q[2][1] - q[3][1]) ** 2
        + (q[1][0] - q[2][0]) ** 2
        + (q[3][0] - q[0][0]) ** 2
    )


def _descend(rays, start):
    angles = list(start)
    for step in TILT_STEPS:
        for _ in range(40):
            best = _rect_cost(rays, angles)
            improved = False
            for index in range(3):
                for delta in (-step, step):
                    trial = list(angles)
                    trial[index] = _clamp(index, trial[index] + delta)
                    cost = _rect_cost(rays, trial)
                    if cost < best - 1e-15:
                        angles, best, improved = trial, cost, True
            if not improved:
                break
    return angles, _rect_cost(rays, angles)


def _tilt_result(rays, angles, focal_length):
    q = _rectify(rays, angles)
    left = (q[0][0] + q[3][0]) / 2.0
    right = (q[1][0] + q[2][0]) / 2.0
    top = (q[0][1] + q[1][1]) / 2.0
    bottom = (q[2][1] + q[3][1]) / 2.0
    ideal = [(left, top), (right, top), (right, bottom), (left, bottom)]
    deviation = sum(
        math.hypot(q[index][0] - ideal[index][0], q[index][1] - ideal[index][1])
        for index in range(4)
    ) / 4.0
    aspect = abs(right - left) / abs(bottom - top) if bottom != top else 0.0
    return {
        "pitch": round(float(angles[0]), 1),
        "yaw": round(float(angles[1]), 1),
        "roll": round(float(angles[2]), 1),
        "aspect": round(float(aspect), 3),
        "residual": round(float(deviation * focal_length), 2),
    }


def solve_tilt(points, width, height, fov, base=(0.0, 0.0, 0.0)):
    """从四个角反解俯仰、偏航、滚转。

    `points` 是画布上的四个角（相对画布中心，源像素单位），`base` 是画这张画布
    用的角度——它只用来把画布坐标换算回相机射线，解出来的仍是绝对角度。
    """
    if float(fov or 0) <= 0:
        raise ValueError("先标定视角，再做透视标定")
    if len(points) != 4:
        raise ValueError("透视标定要四个角")

    focal_length = focal(width, height, fov)
    inverse = np.linalg.inv(_rotation(base))
    ordered = order_quad([(float(x), float(y)) for x, y in points])
    rays = [
        inverse @ np.array([u / focal_length, v / focal_length, 1.0]) for u, v in ordered
    ]

    best = None
    seeds = [(pitch, yaw) for pitch in TILT_SEEDS for yaw in TILT_SEEDS]
    seeds.append((float(base[0]), float(base[1])))
    for pitch, yaw in seeds:
        angles, cost = _descend(rays, (pitch, yaw, 0.0))
        if best is None or cost < best[1]:
            best = (angles, cost)
    return _tilt_result(rays, best[0], focal_length)

