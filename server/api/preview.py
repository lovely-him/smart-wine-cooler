"""摄像头预览：抓一帧，按草稿参数矫正后返回 JPEG。

抓帧比矫正贵得多（开流一次 0.3 秒以上），所以原图按摄像头缓存：
调参数时只重算矫正，不重新开流。换分辨率或主动刷新时才重新抓。
"""

import io
import math
import threading
import time

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from server.vision import calibrate, lens
from server.vision.camera import V4l2Camera

CACHE_SECONDS = 60.0
JPEG_QUALITY = 82
WARMUP_SKIP = 12
LIGHT_SETTLE = 0.4
CANVAS_MEMORY_SHARE = 0.6
# 预览是给人看参数效果的，不需要 4 倍画布那么细：出图长边封顶，按整数倍降。
MAX_PREVIEW_WIDTH = 4096


class LensGeometry(BaseModel):
    """一台摄像头的几何参数：画布、标定、出图都按这一套算。"""

    width: int = 1280
    height: int = 720
    rotate: int = 0
    mirror: str = "none"
    fov: float = 0
    k1: float = 0
    k2: float = 0
    k3: float = 0
    k4: float = 0
    pitch: float = 0
    yaw: float = 0
    roll: float = 0


class PreviewRequest(LensGeometry):
    id: str
    refresh: bool = False


class CalibrateRequest(LensGeometry):
    """`lines` 里的坐标是「整体范围」图上的像素，左上角为原点。"""

    lines: list[list[list[float]]] = []


class CalibrateTiltRequest(LensGeometry):
    """`points` 里的坐标是「整体范围」图上的像素，左上角为原点。"""

    points: list[list[float]] = []


_lock = threading.Lock()
_frames = {}


def _frame(request, hardware, is_observing):
    """按摄像头缓存原图；调参数时复用同一张，避免每次重新开流。"""
    with _lock:
        item = _frames.get(request.id)
        size = (request.width, request.height)
        if (
            item is not None
            and not request.refresh
            and item["size"] == size
            and time.monotonic() - item["at"] < CACHE_SECONDS
        ):
            return item["frame"]
        camera = V4l2Camera(
            {
                "device": request.id,
                "width": request.width,
                "height": request.height,
                "skip": WARMUP_SKIP,
                "batch": 1,
            }
        )
        hardware.set_light(True)
        time.sleep(LIGHT_SETTLE)
        try:
            frame = camera.grab(1)[0]
        finally:
            hardware.sync_light(is_observing())
        _frames[request.id] = {"frame": frame, "size": size, "at": time.monotonic()}
        return frame


def _available_bytes():
    try:
        with open("/proc/meminfo", encoding="ascii") as info:
            for line in info:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return 0


def _check_canvas_memory(width, height, divisor):
    need = lens.canvas_bytes(width, height, divisor)
    room = int(_available_bytes() * CANVAS_MEMORY_SHARE)
    if room and need > room:
        raise HTTPException(
            status_code=400,
            detail=(
                f"这个采样分辨率下画布要 {need // 2**20} MB，"
                f"板子只剩 {room // 2**20} MB 可用，请调低采样或输出"
            ),
        )


def _preview_divisor(width, height):
    """出图长边不超过 MAX_PREVIEW_WIDTH；坐标仍是画布坐标，与这个值无关。"""
    longest = max(width, height) * lens.CANVAS_SCALE
    return max(1, math.ceil(longest / MAX_PREVIEW_WIDTH))


def _frame_size(request):
    """转 90° 时画布的宽高互换。"""
    if request.rotate % 180 != 0:
        return request.height, request.width
    return request.width, request.height


def _frontal(request, points, frame_w, frame_h):
    """画布像素 → 正视图坐标。"""
    return lens.from_canvas(
        points,
        frame_w,
        frame_h,
        request.fov,
        (request.k1, request.k2, request.k3, request.k4),
        request.pitch,
        request.yaw,
        request.roll,
    )


def _render(request, frame, divisor):
    """先摆正画面（镜像 + 安装方向），再画整张画布——和采集流程走同一个函数。"""
    frame = lens.orient(frame, {"mirror": request.mirror, "rotate": request.rotate})
    return lens.overview(
        frame,
        request.fov,
        request.k1,
        request.k2,
        request.k3,
        request.k4,
        request.pitch,
        request.yaw,
        request.roll,
        divisor,
    )


def build_preview_router(hardware, is_observing):
    router = APIRouter()

    @router.post("/api/cameras/preview")
    def preview(request: PreviewRequest):
        frame_w, frame_h = _frame_size(request)
        divisor = _preview_divisor(frame_w, frame_h)
        _check_canvas_memory(frame_w, frame_h, divisor)
        try:
            image = _render(request, _frame(request, hardware, is_observing), divisor)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"取不到画面: {exc}") from exc

        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=JPEG_QUALITY)
        return Response(
            content=buffer.getvalue(),
            media_type="image/jpeg",
            headers={"Cache-Control": "no-store"},
        )

    @router.post("/api/cameras/calibrate")
    def calibrate_lens(request: CalibrateRequest):
        frame_w, frame_h = _frame_size(request)
        lines = [_frontal(request, line, frame_w, frame_h) for line in request.lines]

        try:
            return calibrate.solve(lines, frame_w, frame_h, request.fov, request.k1)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/cameras/calibrate-tilt")
    def calibrate_tilt(request: CalibrateTiltRequest):
        frame_w, frame_h = _frame_size(request)
        points = _frontal(request, request.points, frame_w, frame_h)

        try:
            return calibrate.solve_tilt(
                points,
                frame_w,
                frame_h,
                request.fov,
                (request.pitch, request.yaw, request.roll),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return router
