"""镜头几何：去畸变能不能把弯的拉直。"""

import numpy as np
import pytest
from PIL import Image, ImageDraw

from server.vision import lens

SIZE = (640, 480)


def distort(img, fov):
    """针孔 → 等距投影：拿来做测试输入，跟 undistort 正好互为反向。"""
    src = np.asarray(img.convert("RGB"), dtype=np.float32)
    height, width = src.shape[:2]
    f = lens.focal(width, height, fov)
    cx, cy = width / 2.0, height / 2.0
    ys, xs = np.mgrid[0:height, 0:width].astype(np.float32)
    dx, dy = xs - cx, ys - cy
    r_out = np.hypot(dx, dy)
    theta = r_out / f
    scale = np.where(
        r_out > 1e-6, np.tan(theta) * f / np.maximum(r_out, 1e-6), 1.0
    )
    out = lens._sample(src, cx + dx * scale, cy + dy * scale)
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGB")


def straight_line():
    img = Image.new("RGB", SIZE, (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.line([(80, 300), (560, 300)], fill=(0, 0, 0), width=3)
    return img


def gradient():
    """平滑渐变：两次重采样的插值误差不会被噪声放大。"""
    ys, xs = np.mgrid[0 : SIZE[1], 0 : SIZE[0]]
    arr = np.stack(
        [
            xs * 255 // SIZE[0],
            ys * 255 // SIZE[1],
            np.full_like(xs, 128),
        ],
        axis=-1,
    )
    return Image.fromarray(arr.astype(np.uint8), "RGB")


def dark_rows(img, x):
    """某一列上暗像素的行号。"""
    arr = np.asarray(img.convert("L"), dtype=np.float32)
    return np.where(arr[:, x] < 60)[0]


def test_disabled_returns_same_image():
    img = Image.new("RGB", SIZE, (10, 20, 30))
    assert lens.undistort(img, 0) is img


def test_rotation_happens_before_undistort():
    img = Image.new("RGB", SIZE, (0, 0, 0))
    fixed = lens.fix(img, {"fov": 0, "rotate": 90})
    assert fixed.size == (SIZE[1], SIZE[0])


def test_rotation_and_undistort_commute():
    """先转再矫正 与 先矫正再转，结果应该一致——畸变径向对称，旋转绕中心。"""
    img = gradient()
    rotated_first = lens.undistort(img.rotate(90, expand=True), 160)
    warped_first = lens.undistort(img, 160).rotate(90, expand=True)
    assert rotated_first.size == warped_first.size
    diff = np.abs(
        np.asarray(rotated_first, dtype=np.float32)
        - np.asarray(warped_first, dtype=np.float32)
    ).mean()
    assert float(diff) < 3.0


def test_center_is_untouched():
    img = straight_line()
    fixed = lens.undistort(img, 160)
    assert fixed.size == SIZE
    center = np.asarray(img, dtype=np.float32)[240, 320]
    moved = np.asarray(fixed, dtype=np.float32)[240, 320]
    assert np.allclose(center, moved, atol=6)


def test_bent_line_becomes_straight():
    """等距投影里偏心的直线是弯的，去畸变后应该变直。"""
    fov = 160
    warped = distort(straight_line(), fov)
    fixed = lens.undistort(warped, fov)

    rows = [dark_rows(fixed, x) for x in (200, 320, 440)]
    rows = [item.mean() for item in rows if item.size]
    assert len(rows) == 3
    assert max(rows) - min(rows) < 3.0


def test_round_trip_keeps_center_region():
    img = straight_line()
    fov = 160
    restored = lens.undistort(distort(img, fov), fov)
    box = (160, 120, 480, 360)
    left = np.asarray(img.crop(box), dtype=np.float32)
    right = np.asarray(restored.crop(box), dtype=np.float32)
    assert float(np.abs(left - right).mean()) < 8.0


def test_overview_covers_the_whole_canvas():
    img = straight_line()
    small = lens.undistort(img, 160)
    wide = lens.overview(img, 160)
    assert small.size == SIZE
    assert wide.size == (SIZE[0] * 4, SIZE[1] * 4)


@pytest.mark.parametrize("fov", [120, 160, 180])
def test_center_view_has_no_black_corners(fov):
    """居中时源图完全盖住输出，不该有黑角。"""
    img = Image.new("RGB", SIZE, (200, 200, 200))
    fixed = lens.undistort(img, fov)
    corners = [np.asarray(fixed)[0, 0], np.asarray(fixed)[-1, -1]]
    assert all(float(pixel.mean()) > 150 for pixel in corners)


def test_pan_shifts_the_view():
    """往右偏就应该看到原图右边的东西。"""
    img = Image.new("RGB", SIZE, (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([480, 0, 639, 479], fill=(0, 0, 0))
    centered = lens.undistort(img, 160)
    shifted = lens.undistort(img, 160, pan_x=1.0)
    assert float(np.asarray(centered).mean()) > float(np.asarray(shifted).mean())


# ── 输出尺寸与画布语义 ──
def black_ratio(img):
    return 1 - (np.asarray(img.convert("RGB")).max(axis=2) > 0).mean()


def test_output_size_is_independent():
    """输出尺寸可以低于源尺寸；同比例时框正好盖住源图，不该有黑边。"""
    img = Image.new("RGB", SIZE, (200, 200, 200))
    out = lens.undistort(img, 160, size=(320, 240))
    assert out.size == (320, 240)
    assert black_ratio(out) == 0.0


def test_frame_follows_output_aspect():
    """输出换成 16:9 时框跟着变 16:9：不拉伸、不补黑边，只是纵向少取一些。"""
    blank = Image.new("RGB", SIZE, (255, 255, 255))
    assert black_ratio(lens.undistort(blank, 120, size=(320, 180))) == 0.0

    square = Image.new("RGB", SIZE, (255, 255, 255))
    ImageDraw.Draw(square).rectangle([280, 200, 359, 279], fill=(0, 0, 0))
    arr = np.asarray(lens.undistort(square, 120, size=(320, 180)), dtype=np.float32)
    grey = arr.mean(axis=2)
    rows = np.where((grey < 100).any(axis=1))[0]
    cols = np.where((grey < 100).any(axis=0))[0]

    assert 0.85 < (cols[-1] - cols[0]) / (rows[-1] - rows[0]) < 1.15


def test_overview_is_always_four_times_the_source():
    """fov=0 也要给 4 倍画布：标定坐标按画布算，不能时大时小。"""
    img = Image.new("RGB", SIZE, (200, 200, 200))
    canvas = lens.overview(img, 0)
    arr = np.asarray(canvas)

    assert canvas.size == (SIZE[0] * 4, SIZE[1] * 4)
    assert arr[0, 0].max() == 0
    assert arr[arr.shape[0] // 2, arr.shape[1] // 2].mean() > 150
    assert black_ratio(canvas) > 0.9


def test_canvas_without_correction_keeps_source_pixels():
    """不矫正时画布是直接贴图：那块必须和源图逐像素相同，不能被浮点四舍五入。"""
    img = gradient()
    canvas = np.asarray(lens.overview(img, 0))
    src = np.asarray(img)
    top = (canvas.shape[0] - src.shape[0]) // 2
    left = (canvas.shape[1] - src.shape[1]) // 2

    assert np.array_equal(canvas[top : top + src.shape[0], left : left + src.shape[1]], src)


def test_canvas_bytes_matches_the_real_canvas():
    canvas = lens.overview(Image.new("RGB", (320, 240)), 0)
    assert lens.canvas_bytes(320, 240) == canvas.size[0] * canvas.size[1] * 3


def test_overview_divisor_shrinks_the_output_without_moving_the_frame():
    """预览降分辨率：边长按 divisor 缩，取景范围（黑边比例）不变。"""
    img = gradient()
    full = lens.overview(img, 160, divisor=1)
    small = lens.overview(img, 160, divisor=4)

    assert full.size == (SIZE[0] * 4, SIZE[1] * 4)
    assert small.size == SIZE
    assert abs(black_ratio(full) - black_ratio(small)) < 0.05


def test_uncorrected_canvas_keeps_the_source_at_a_quarter_wide():
    """fov=0 时源图恒占画布 1/4 宽高（前端取景框的数学依赖它），降分辨率也不能变。"""
    img = Image.new("RGB", SIZE, (200, 200, 200))
    full = lens.overview(img, 0)
    small = lens.overview(img, 0, divisor=4)

    assert small.size == SIZE
    assert abs(black_ratio(full) - black_ratio(small)) < 0.05


def test_canvas_bytes_follows_the_divisor():
    assert lens.canvas_bytes(320, 240) == 320 * 4 * 240 * 4 * 3
    assert lens.canvas_bytes(320, 240, 4) == 320 * 240 * 3


@pytest.mark.parametrize("fov", [-1, 181, 200])
def test_rejects_fov_out_of_range(fov):
    img = Image.new("RGB", SIZE, (10, 10, 10))
    with pytest.raises(ValueError):
        lens.undistort(img, fov)
    with pytest.raises(ValueError):
        lens.overview(img, fov)


def test_fix_applies_output_size():
    """out_w/out_h 填的是旋转前的坐标，落盘尺寸随朝向交换。"""
    img = Image.new("RGB", SIZE, (200, 200, 200))
    cfg = {"fov": 160, "out_w": 320, "out_h": 240}

    assert lens.fix(img, {**cfg, "rotate": 0}).size == (320, 240)
    assert lens.fix(img, {**cfg, "rotate": 90}).size == (240, 320)


def test_no_correction_crops_instead_of_stretching():
    """fov=0 换输出比例时按比例裁切：正方形特征不能被拉成矩形。"""
    img = Image.new("RGB", SIZE, (255, 255, 255))
    ImageDraw.Draw(img).rectangle([260, 180, 379, 299], fill=(0, 0, 0))

    arr = np.asarray(lens.undistort(img, 0, size=(240, 240)), dtype=np.float32)
    grey = arr.mean(axis=2)
    rows = np.where((grey < 100).any(axis=1))[0]
    cols = np.where((grey < 100).any(axis=0))[0]

    assert 0.9 < (cols[-1] - cols[0]) / (rows[-1] - rows[0]) < 1.1


def test_pan_works_without_correction():
    """视角填 0 也要能偏：取景框跟矫正无关。"""
    img = Image.new("RGB", SIZE, (255, 255, 255))
    ImageDraw.Draw(img).rectangle([480, 0, 639, 479], fill=(0, 0, 0))
    centered = lens.undistort(img, 0, size=(320, 240))
    shifted = lens.undistort(img, 0, size=(320, 240), pan_x=1.0)

    assert float(np.asarray(centered).mean()) > float(np.asarray(shifted).mean())


def test_scale_works_without_correction():
    """视角填 0 时缩放同样有效：框变宽，方块就变小。"""
    narrow = lens.undistort(centered_square(), 0, size=(320, 240))
    wide = lens.undistort(centered_square(), 0, scale=2.0, size=(320, 240))

    assert 70 <= square_width(narrow) <= 90
    assert 32 <= square_width(wide) <= 48


# ── 缩放语义 ──
def centered_square():
    img = Image.new("RGB", SIZE, (255, 255, 255))
    ImageDraw.Draw(img).rectangle([280, 200, 359, 279], fill=(0, 0, 0))
    return img


def square_width(img):
    cols = np.where((np.asarray(img, dtype=np.float32).mean(axis=2) < 100).any(axis=0))[0]
    return cols[-1] - cols[0] + 1


def test_scale_one_is_one_to_one():
    """scale=1 时框里一个源像素正好落在一个输出像素上：80px 的方块还是 80px。"""
    out = lens.undistort(centered_square(), 160, size=(320, 240))
    assert out.size == (320, 240)
    assert 70 <= square_width(out) <= 90


def test_scale_widens_the_frame():
    """scale 翻倍 = 框宽翻倍，同样多的输出像素装下两倍范围，方块缩一半。"""
    out = lens.undistort(centered_square(), 160, scale=2.0, size=(320, 240))
    assert 32 <= square_width(out) <= 48


def test_scale_is_carried_by_fix():
    img = Image.new("RGB", SIZE, (200, 200, 200))
    cfg = {"fov": 160, "out_w": 320, "out_h": 240}
    assert square_width(lens.fix(centered_square(), {**cfg, "scale": 1.0})) > square_width(
        lens.fix(centered_square(), {**cfg, "scale": 2.0})
    )
    assert lens.fix(img, {**cfg, "scale": 2.0}).size == (320, 240)


# ── 透视校正 ──
def line_rows(img, x=320, top=100, bottom=420):
    column = np.asarray(img.convert("L"), dtype=np.float32)[top:bottom, x]
    found = np.where(column < 60)[0]
    return int(found.min()) + top, int(found.max()) + top


def line_cols(img, y=240, left=40, right=600):
    row = np.asarray(img.convert("L"), dtype=np.float32)[y, left:right]
    found = np.where(row < 60)[0]
    return int(found.min()) + left, int(found.max()) + left


def test_tilt_matrix_is_identity_at_zero():
    assert lens.tilt_matrix(0, 0, 0) is None


def test_tilt_zero_leaves_result_alone():
    plain = lens.undistort(centered_square(), 160, size=(320, 240))
    zero = lens.undistort(centered_square(), 160, pitch=0, yaw=0, roll=0, size=(320, 240))
    assert np.array_equal(np.asarray(plain), np.asarray(zero))


def test_pitched_up_lifts_the_content():
    """正俯仰 = 抬头：抬头时源图内容整体往上走，画布窗口跟着上移（偏移为负）。"""
    coeffs = (0.0, 0.0, 0.0, 0.0)
    up = lens.canvas_offset(SIZE[0], SIZE[1], 160.0, coeffs, 10.0, 0.0, 0.0)
    down = lens.canvas_offset(SIZE[0], SIZE[1], 160.0, coeffs, -10.0, 0.0, 0.0)
    assert up[1] < -20
    assert down[1] > 20


def test_tilt_is_carried_by_fix():
    cfg = {"fov": 160, "out_w": 320, "out_h": 240}
    level = lens.fix(centered_square(), cfg)
    tilted = lens.fix(centered_square(), {**cfg, "pitch": 15.0})
    assert not np.array_equal(np.asarray(level), np.asarray(tilted))


# ── 画布偏移 ──
BOARD = (1280, 720, 133.5, (0.055, 0.0, 0.0, 0.0))


def test_canvas_offset_is_zero_without_tilt():
    width, height, fov, coeffs = BOARD
    assert lens.canvas_offset(width, height, fov, coeffs, 0.0, 0.0, 0.0) == (0.0, 0.0)


def test_canvas_offset_brings_content_back_into_the_canvas():
    """板载那台俯仰 -45.7° 的镜头：偏移之后四条边中点都落在 4 倍画布里。"""
    width, height, fov, coeffs = BOARD
    tilt = (-45.7, -0.4, 0.4)
    offset_x, offset_y = lens.canvas_offset(width, height, fov, coeffs, *tilt)
    assert offset_y > 0
    matrix = np.asarray(lens.tilt_matrix(*tilt), dtype=np.float64)
    f = lens.focal(width, height, fov)
    for dx, dy in (
        (0.0, -height / 2),
        (0.0, height / 2),
        (-width / 2, 0.0),
        (width / 2, 0.0),
    ):
        u, v = lens._frontal(dx, dy, f, coeffs, matrix)
        assert abs(u - offset_x) <= 2 * width
        assert abs(v - offset_y) <= 2 * height


def test_output_center_matches_the_canvas_center():
    """出图和画布走的是同一套坐标：pan=0 时出图正好是画布正中那一块。"""
    fov = 150.0
    img = gradient()
    out = np.asarray(lens.undistort(img, fov, pitch=30.0), dtype=np.float32)
    canvas = np.asarray(lens.overview(img, fov, pitch=30.0), dtype=np.float32)
    top = (canvas.shape[0] - SIZE[1]) // 2
    left = (canvas.shape[1] - SIZE[0]) // 2
    crop = canvas[top : top + SIZE[1], left : left + SIZE[0]]
    assert np.abs(out - crop).mean() < 2.0


def corner_marked():
    """一张上下左右都不对称的图：任何翻转或旋转都能分辨出来。"""
    img = Image.new("RGB", (6, 4), (0, 0, 0))
    img.putpixel((0, 0), (255, 0, 0))
    return img


def test_orient_without_mirror_or_rotate_keeps_the_image():
    img = corner_marked()
    assert np.array_equal(np.asarray(lens.orient(img, {})), np.asarray(img))


def test_vertical_mirror_flips_top_and_bottom():
    img = corner_marked()
    out = lens.orient(img, {"mirror": "vertical"})
    assert out.getpixel((0, out.height - 1)) == (255, 0, 0)
    assert out.getpixel((0, 0)) == (0, 0, 0)


def test_horizontal_mirror_flips_left_and_right():
    img = corner_marked()
    out = lens.orient(img, {"mirror": "horizontal"})
    assert out.getpixel((out.width - 1, 0)) == (255, 0, 0)
    assert out.getpixel((0, 0)) == (0, 0, 0)


def test_both_mirrors_equal_a_half_turn():
    img = corner_marked()
    both = lens.orient(img, {"mirror": "both"})
    turned = lens.orient(img, {"rotate": 180})
    assert np.array_equal(np.asarray(both), np.asarray(turned))


def test_mirror_runs_before_rotation():
    img = corner_marked()
    out = lens.orient(img, {"mirror": "horizontal", "rotate": 90})
    expected = img.transpose(Image.FLIP_LEFT_RIGHT).rotate(90, expand=True)
    reverse_order = img.rotate(90, expand=True).transpose(Image.FLIP_LEFT_RIGHT)
    assert np.array_equal(np.asarray(out), np.asarray(expected))
    assert not np.array_equal(np.asarray(out), np.asarray(reverse_order))


def test_unknown_mirror_falls_back_to_no_mirror():
    img = corner_marked()
    out = lens.orient(img, {"mirror": "diagonal"})
    assert np.array_equal(np.asarray(out), np.asarray(img))
