"""摄像头清单与柜层清单：默认值、层数上限、引用完整性。"""

import json

import pytest

from server.platform import layers


def cameras_json(*items):
    return json.dumps(list(items))


def layers_json(*items):
    return json.dumps(list(items))


def test_default_is_one_camera_and_one_layer():
    cameras = layers.parse_cameras("")
    parsed = layers.parse_layers("", {camera.id for camera in cameras})
    assert len(cameras) == 1
    assert len(parsed) == 1
    assert parsed[0].name == "第一层"
    assert parsed[0].camera == cameras[0].id


def test_default_json_round_trips():
    cameras = layers.parse_cameras(layers.default_cameras_json())
    parsed = layers.parse_layers(layers.default_layers_json(), {c.id for c in cameras})
    assert layers.dump_cameras(cameras) == layers.default_cameras_json()
    assert layers.dump_layers(parsed) == layers.default_layers_json()


def test_new_camera_starts_at_zero_degrees():
    assert layers.parse_cameras("")[0].rotate == 0


def test_duplicate_layer_id_rejected():
    raw = layers_json({"id": "same", "camera": "cam"}, {"id": "same", "camera": "cam"})
    with pytest.raises(ValueError, match="重复"):
        layers.parse_layers(raw, {"cam"})


def test_layer_pointing_at_unknown_camera_rejected():
    with pytest.raises(ValueError, match="不存在的摄像头"):
        layers.parse_layers(layers_json({"id": "L1", "camera": "ghost"}), {"cam"})


def test_whole_pair_validated_together():
    cameras = cameras_json({"id": "cam", "label": "c"})
    assert layers.validate(cameras, layers_json({"id": "L1", "camera": "cam"})) is None
    with pytest.raises(ValueError, match="不存在的摄像头"):
        layers.validate(cameras, layers_json({"id": "L1", "camera": "ghost"}))


def test_unknown_backend_rejected():
    with pytest.raises(ValueError, match="未知采集后端"):
        layers.parse_cameras(cameras_json({"id": "cam", "label": "c", "backend": "hdmi"}))


def test_blank_name_falls_back_to_position():
    parsed = layers.parse_layers(layers_json({"id": "a", "name": "   ", "camera": "cam"}), {"cam"})
    assert parsed[0].name == "第 1 层"


def test_broken_json_is_reported():
    with pytest.raises(ValueError, match="不是合法 JSON"):
        layers.parse_cameras("[{")
    with pytest.raises(ValueError, match="不是合法 JSON"):
        layers.parse_layers("[{", {"cam"})


def test_output_size_defaults_to_sample_size():
    camera = layers.parse_cameras(cameras_json({"id": "cam", "width": 1280, "height": 720}))[0]
    assert (camera.out_width, camera.out_height) == (0, 0)


def test_output_size_is_clamped_to_sample_size():
    """输出不能比采样还大；比较用旋转前的坐标，换朝向不该让配置越界。"""
    raw = cameras_json(
        {"id": "cam", "width": 1280, "height": 720, "rotate": 90,
         "outWidth": 800, "outHeight": 2000}
    )
    camera = layers.parse_cameras(raw)[0]
    assert (camera.out_width, camera.out_height) == (800, 720)


def test_output_size_survives_round_trip():
    raw = cameras_json(
        {"id": "cam", "width": 3264, "height": 2448, "outWidth": 1600, "outHeight": 1200}
    )
    camera = layers.parse_cameras(raw)[0]
    assert (camera.out_width, camera.out_height) == (1600, 1200)
    assert layers.dump_cameras([camera]) == layers.dump_cameras(layers.parse_cameras(
        layers.dump_cameras([camera])
    ))


def test_scale_defaults_to_one_to_one():
    camera = layers.parse_cameras(cameras_json({"id": "cam", "width": 1280, "height": 720}))[0]
    assert camera.scale == 1.0


def test_scale_limit_fills_the_canvas():
    """上限是框铺满画布：2560×1440 取 1280×720 出来，最多能放大到 8 倍。"""
    assert layers.scale_limit(2560, 1440, 1280, 720) == 8.0
    assert layers.scale_limit(1280, 720, 1280, 720) == 4.0
    assert layers.scale_limit(1280, 720, 0, 0) == 4.0


def test_scale_limit_takes_the_tighter_side():
    assert layers.scale_limit(2560, 1440, 2560, 720) == 4.0


def test_scale_is_clamped_to_the_canvas():
    raw = cameras_json(
        {"id": "cam", "width": 2560, "height": 1440,
         "outWidth": 1280, "outHeight": 720, "scale": 99}
    )
    assert layers.parse_cameras(raw)[0].scale == 8.0


def test_scale_never_goes_below_one():
    assert layers.parse_cameras(cameras_json({"id": "cam", "scale": 0.5}))[0].scale == 1.0
    assert layers.parse_cameras(cameras_json({"id": "cam", "scale": "x"}))[0].scale == 1.0


def test_fov_is_clamped_into_range():
    """超过上限按上限算——归零等于把矫正关掉，跟用户输入的意思相反。"""
    assert layers.parse_cameras(cameras_json({"id": "cam", "fov": 181}))[0].fov == 180.0
    assert layers.parse_cameras(cameras_json({"id": "cam", "fov": -5}))[0].fov == 0.0
    assert layers.parse_cameras(cameras_json({"id": "cam", "fov": 120}))[0].fov == 120.0


def test_tilt_defaults_to_zero_and_is_clamped():
    camera = layers.parse_cameras(cameras_json({"id": "cam"}))[0]
    assert (camera.pitch, camera.yaw, camera.roll) == (0.0, 0.0, 0.0)
    assert layers.parse_cameras(cameras_json({"id": "cam", "pitch": 100}))[0].pitch == 70.0
    assert layers.parse_cameras(cameras_json({"id": "cam", "yaw": -100}))[0].yaw == -70.0
    assert layers.parse_cameras(cameras_json({"id": "cam", "roll": 45}))[0].roll == 30.0
    assert layers.parse_cameras(cameras_json({"id": "cam", "roll": "x"}))[0].roll == 0.0


def test_tilt_survives_dump_round_trip():
    raw = cameras_json({"id": "cam", "pitch": 12.5, "yaw": -8.0, "roll": 3.0})
    cameras = layers.parse_cameras(raw)
    assert layers.parse_cameras(layers.dump_cameras(cameras)) == cameras


def test_mirror_defaults_to_none_and_round_trips():
    cameras = layers.parse_cameras(cameras_json({"id": "cam", "label": "c"}))
    assert cameras[0].mirror == "none"

    raw = cameras_json({"id": "cam", "label": "c", "mirror": "both"})
    parsed = layers.parse_cameras(raw)
    assert parsed[0].mirror == "both"
    assert json.loads(layers.dump_cameras(parsed))[0]["mirror"] == "both"


def test_unknown_mirror_falls_back_to_none():
    cameras = layers.parse_cameras(cameras_json({"id": "cam", "label": "c", "mirror": "斜着"}))
    assert cameras[0].mirror == "none"
