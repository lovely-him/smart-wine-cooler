"""预览接口：出图分辨率有上限，画布装不下就得当场拒绝，不能把进程撑死。"""

import pytest
from fastapi import HTTPException

from server.api import preview


def test_divisor_caps_the_longest_side():
    """画布再大，出图长边也不超过 MAX_PREVIEW_WIDTH。"""
    for width, height in ((3840, 3104), (1280, 720), (640, 480)):
        divisor = preview._preview_divisor(width, height)
        assert max(width, height) * 4 / divisor <= preview.MAX_PREVIEW_WIDTH


def test_canvas_memory_guard_rejects_when_the_board_is_starved(monkeypatch):
    monkeypatch.setattr(preview, "_available_bytes", lambda: 10 * 2**20)
    with pytest.raises(HTTPException) as caught:
        preview._check_canvas_memory(3840, 3104, preview._preview_divisor(3840, 3104))
    assert caught.value.status_code == 400
    assert "画布" in caught.value.detail


def test_canvas_memory_guard_allows_normal_sizes(monkeypatch):
    monkeypatch.setattr(preview, "_available_bytes", lambda: 2 * 2**30)
    assert preview._check_canvas_memory(3840, 3104, preview._preview_divisor(3840, 3104)) is None
