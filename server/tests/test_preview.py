"""预览接口：画布装不下就得当场拒绝，不能把进程撑死。"""

import pytest
from fastapi import HTTPException

from server.api import preview


def test_canvas_memory_guard_rejects_absurd_sizes():
    with pytest.raises(HTTPException) as caught:
        preview._check_canvas_memory(100000, 100000)
    assert caught.value.status_code == 400
    assert "画布" in caught.value.detail


def test_canvas_memory_guard_allows_normal_sizes():
    assert preview._check_canvas_memory(1280, 720) is None
