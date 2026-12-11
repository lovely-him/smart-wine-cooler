"""直线标定：能不能从几条平行线把已知参数解回来。"""

import numpy as np
import pytest

from server.vision import calibrate, lens

WIDTH, HEIGHT = 1280, 720
XS = (-450.0, -300.0, -150.0, 0.0, 150.0, 300.0, 450.0)


def seen_position(x, y, fov, k1):
    """原图坐标 → 画布坐标；视角 0 时画布就是原图。"""
    if not fov:
        return x - WIDTH / 2.0, y - HEIGHT / 2.0
    return calibrate.to_screen(x, y, WIDTH, HEIGHT, fov, k1)


def make_lines(true_fov, true_k1, seen_fov, seen_k1, offsets=(-220.0, 0.0, 220.0)):
    """造一组平行线：理想图上的直线 → 原图 → 用「当前参数」看到的画面。"""
    lines = []
    for offset in offsets:
        view = []
        for u, v in ((x, offset) for x in XS):
            x, y = calibrate.to_source(u, v, WIDTH, HEIGHT, true_fov, true_k1)
            view.append(seen_position(x, y, seen_fov, seen_k1))
        lines.append(view)
    return lines


def test_point_mapping_round_trip():
    for u, v in ((0.0, 0.0), (300.0, 150.0), (-420.0, -260.0)):
        x, y = calibrate.to_source(u, v, WIDTH, HEIGHT, 160.0, -0.05)
        back_u, back_v = calibrate.to_screen(x, y, WIDTH, HEIGHT, 160.0, -0.05)
        assert back_u == pytest.approx(u, abs=0.5)
        assert back_v == pytest.approx(v, abs=0.5)


def test_solve_recovers_known_parameters():
    lines = make_lines(160.0, -0.05, seen_fov=180.0, seen_k1=0.0)
    result = calibrate.solve(lines, WIDTH, HEIGHT, 180.0, 0.0)
    assert result["fov"] == pytest.approx(160.0, abs=2.5)
    assert result["k1"] == pytest.approx(-0.05, abs=0.06)
    assert result["residual"] < 2.0


def test_solve_survives_a_wrong_starting_point():
    lines = make_lines(158.0, 0.0, seen_fov=120.0, seen_k1=0.2)
    result = calibrate.solve(lines, WIDTH, HEIGHT, 120.0, 0.2)
    assert result["fov"] == pytest.approx(158.0, abs=3.0)


def test_solve_when_the_canvas_is_the_raw_image():
    """视角 0 = 画布就是原图：反算必须只平移，不能按 180° 去压坐标。"""
    lines = make_lines(150.0, -0.2, seen_fov=0.0, seen_k1=0.0)
    result = calibrate.solve(lines, WIDTH, HEIGHT, 0.0, 0.0)
    assert result["fov"] == pytest.approx(150.0, abs=2.0)
    assert result["k1"] == pytest.approx(-0.2, abs=0.05)


def test_result_stays_inside_the_search_range():
    """细化搜索不能跑出 100–180° 与 ±0.5：越界的值存不进配置。"""
    lines = make_lines(150.0, -0.2, seen_fov=173.0, seen_k1=-0.29)
    result = calibrate.solve(lines, WIDTH, HEIGHT, 173.0, -0.29)
    assert 100.0 <= result["fov"] <= 180.0
    assert -0.5 <= result["k1"] <= 0.5


def test_single_line_only_solves_fov():
    # 线必须偏离画面中心：穿过中心的直线在径向畸变下始终是直的，定不了参数
    lines = make_lines(150.0, 0.0, seen_fov=180.0, seen_k1=0.0, offsets=(220.0,))
    result = calibrate.solve(lines, WIDTH, HEIGHT, 180.0, 0.0)
    assert result["fov"] == pytest.approx(150.0, abs=4.0)
    assert result["k1"] == 0.0


def test_too_few_points_rejected():
    with pytest.raises(ValueError):
        calibrate.solve([[(0.0, 0.0), (1.0, 0.0)]], WIDTH, HEIGHT, 160.0)


# ── 透视标定 ──
QUAD_W, QUAD_H, QUAD_FOV = 640, 480, 160.0
HALF = (0.25, 0.3125)


def as_matrix(angles):
    matrix = lens.tilt_matrix(*angles)
    return np.eye(3) if matrix is None else np.asarray(matrix, dtype=np.float64)


def quad_on_canvas(truth, base=(0.0, 0.0, 0.0)):
    """把正视图上的矩形按 truth 摆成相机看到的样子，再按 base 画到画布上。"""
    f = lens.focal(QUAD_W, QUAD_H, QUAD_FOV)
    matrix = as_matrix(base) @ np.linalg.inv(as_matrix(truth))
    corners = ((-1, -1), (1, -1), (1, 1), (-1, 1))
    points = []
    for sx, sy in corners:
        e = matrix @ np.array([sx * HALF[0], sy * HALF[1], 1.0])
        points.append((float(e[0] / e[2] * f), float(e[1] / e[2] * f)))
    return points


def test_solve_tilt_recovers_known_angles():
    points = quad_on_canvas((22.0, 9.0, 0.0))
    result = calibrate.solve_tilt(points, QUAD_W, QUAD_H, QUAD_FOV)
    assert result["pitch"] == pytest.approx(22.0, abs=1.5)
    assert result["yaw"] == pytest.approx(9.0, abs=1.5)
    assert result["roll"] == pytest.approx(0.0, abs=1.5)
    assert result["aspect"] == pytest.approx(HALF[0] / HALF[1], abs=0.05)
    assert result["residual"] == pytest.approx(0.0, abs=1.0)


def test_solve_tilt_returns_absolute_angles():
    """画布按当前角度渲染时，解出来的仍是绝对角度，不是增量。"""
    base = (8.0, -5.0, 2.0)
    points = quad_on_canvas((18.0, -12.0, 4.0), base)
    result = calibrate.solve_tilt(points, QUAD_W, QUAD_H, QUAD_FOV, base)
    assert result["pitch"] == pytest.approx(18.0, abs=1.5)
    assert result["yaw"] == pytest.approx(-12.0, abs=1.5)
    assert result["roll"] == pytest.approx(4.0, abs=1.5)


def test_order_quad_ignores_click_order():
    corners = [(10.0, 10.0), (90.0, 10.0), (90.0, 60.0), (10.0, 60.0)]
    assert calibrate.order_quad([corners[2], corners[0], corners[3], corners[1]]) == corners


def test_solve_tilt_rejects_bad_input():
    points = quad_on_canvas((10.0, 0.0, 0.0))
    with pytest.raises(ValueError):
        calibrate.solve_tilt(points, QUAD_W, QUAD_H, 0.0)
    with pytest.raises(ValueError):
        calibrate.solve_tilt(points[:3], QUAD_W, QUAD_H, QUAD_FOV)


def test_mirroring_the_lines_does_not_change_the_solution():
    """镜像画面后重新画线，解出来的 fov/k 应该一样——径向对称量对镜像不变。"""
    lines = make_lines(160.0, -0.05, seen_fov=180.0, seen_k1=0.0)
    base = calibrate.solve(lines, WIDTH, HEIGHT, 180.0, 0.0)
    mirrored = [[(-x, y) for x, y in line] for line in lines]
    flipped = calibrate.solve(mirrored, WIDTH, HEIGHT, 180.0, 0.0)
    assert flipped["fov"] == pytest.approx(base["fov"], abs=0.05)
    assert flipped["k1"] == pytest.approx(base["k1"], abs=0.005)
