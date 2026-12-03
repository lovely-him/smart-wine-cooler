"""摄像头能力枚举：从 v4l2-ctl 的输出里只挑指定格式的尺寸。"""

import pytest

from server.vision import camera

OUTPUT = """\
Driver Info:
\tDriver name      : uvcvideo
\tCard type        : USB HD Camera

ioctl: VIDIOC_ENUM_FMT
\tType: Video Capture

\t[0]: 'MJPG' (Motion-JPEG, compressed)
\t\tSize: Discrete 3264x2448
\t\t\tInterval: Discrete 0.033s (30.000 fps)
\t\tSize: Discrete 1920x1080
\t\t\tInterval: Discrete 0.033s (30.000 fps)
\t[1]: 'YUYV' (YUYV 4:2:2)
\t\tSize: Discrete 1280x720
\t\t\tInterval: Discrete 0.100s (10.000 fps)
"""


def test_only_the_requested_format_is_listed(monkeypatch):
    """只取 MJPG 段，并且按宽再高排好——设置页的下拉直接用它。"""
    monkeypatch.setattr(camera, "_run_v4l2ctl", lambda device, extra: OUTPUT)
    assert camera.list_sizes("/dev/video9") == [(1920, 1080), (3264, 2448)]


def test_other_format_can_be_asked_for(monkeypatch):
    monkeypatch.setattr(camera, "_run_v4l2ctl", lambda device, extra: OUTPUT)
    assert camera.list_sizes("/dev/video9", "YUYV") == [(1280, 720)]


def test_duplicate_sizes_collapse(monkeypatch):
    text = "\t[0]: 'MJPG' (x)\n\t\tSize: Discrete 640x480\n\t\tSize: Discrete 640x480\n"
    monkeypatch.setattr(camera, "_run_v4l2ctl", lambda device, extra: text)
    assert camera.list_sizes("/dev/video9") == [(640, 480)]


def test_device_error_surfaces(monkeypatch):
    def boom(device, extra):
        raise RuntimeError("打不开摄像头")

    monkeypatch.setattr(camera, "_run_v4l2ctl", boom)
    with pytest.raises(RuntimeError, match="打不开"):
        camera.list_sizes("/dev/video9")
