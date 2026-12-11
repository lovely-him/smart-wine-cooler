"""摄像头清单与柜层清单。

`cam.cameras` 描述每台采集源自己的参数，`cam.layers` 只引用摄像头。
参数跟摄像头走——同一个摄像头看多层时只有一份真值，不会出现两层朝向不一致。
两份配置分开存，保存时由 `validate` 一起校验引用完整性。
"""

import json
from dataclasses import dataclass

from . import bootstrap

BACKENDS = ("v4l2", "image_dir")
ANGLES = (0, 90, 180, 270)
MIRRORS = ("none", "vertical", "horizontal", "both")
CANVAS_SCALE = 4.0
MAX_FOV = 180.0
MAX_PITCH = 70.0
MAX_YAW = 70.0
MAX_ROLL = 30.0


@dataclass(frozen=True)
class CameraConfig:
    id: str
    label: str
    backend: str
    width: int
    height: int
    rotate: int
    mirror: str = "none"
    directory: str = ""
    out_width: int = 0
    out_height: int = 0
    fov: float = 0.0
    k1: float = 0.0
    k2: float = 0.0
    k3: float = 0.0
    k4: float = 0.0
    pan_x: float = 0.0
    pan_y: float = 0.0
    scale: float = 1.0
    pitch: float = 0.0
    yaw: float = 0.0
    roll: float = 0.0


@dataclass(frozen=True)
class LayerConfig:
    id: str
    name: str
    camera: str


def default_camera():
    return CameraConfig(
        id=bootstrap.CAMERA_DEVICE,
        label="摄像头 1",
        backend=bootstrap.CAMERA_BACKEND,
        width=bootstrap.CAMERA_WIDTH,
        height=bootstrap.CAMERA_HEIGHT,
        rotate=0,
        mirror="none",
        directory=str(bootstrap.CAMERA_IMAGE_DIR),
    )


def dump_cameras(cameras):
    return json.dumps(
        [
            {
                "id": camera.id,
                "label": camera.label,
                "backend": camera.backend,
                "width": camera.width,
                "height": camera.height,
                "rotate": camera.rotate,
                "mirror": camera.mirror,
                "dir": camera.directory,
                "outWidth": camera.out_width,
                "outHeight": camera.out_height,
                "fov": camera.fov,
                "k1": camera.k1,
                "k2": camera.k2,
                "k3": camera.k3,
                "k4": camera.k4,
                "panX": camera.pan_x,
                "panY": camera.pan_y,
                "scale": camera.scale,
                "pitch": camera.pitch,
                "yaw": camera.yaw,
                "roll": camera.roll,
            }
            for camera in cameras
        ],
        ensure_ascii=False,
    )


def dump_layers(layers):
    return json.dumps(
        [{"id": layer.id, "name": layer.name, "camera": layer.camera} for layer in layers],
        ensure_ascii=False,
    )


def default_cameras_json():
    return dump_cameras([default_camera()])


def default_layers_json():
    return dump_layers([LayerConfig(id="layer1", name="第一层", camera=default_camera().id)])


def parse_cameras(raw):
    if not raw or not str(raw).strip():
        return [default_camera()]
    try:
        items = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError as exc:
        raise ValueError(f"摄像头配置不是合法 JSON: {exc}") from exc
    if not isinstance(items, list) or not items:
        raise ValueError("至少要有一台摄像头")

    cameras = []
    seen = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"第 {index + 1} 台摄像头不是一条配置")
        camera_id = str(item.get("id") or "").strip()
        if not camera_id:
            raise ValueError(f"第 {index + 1} 台摄像头缺少设备标识")
        if camera_id in seen:
            raise ValueError(f"摄像头重复: {camera_id}")
        seen.add(camera_id)
        backend = str(item.get("backend") or "v4l2")
        if backend not in BACKENDS:
            raise ValueError(f"未知采集后端: {backend}")
        width = _positive(item.get("width"), bootstrap.CAMERA_WIDTH)
        height = _positive(item.get("height"), bootstrap.CAMERA_HEIGHT)
        rotate = _angle(item.get("rotate"))
        mirror = _mirror(item.get("mirror"))
        out_width = _out_size(item.get("outWidth"), width)
        out_height = _out_size(item.get("outHeight"), height)
        # 输出分辨率与采样分辨率一样，都填**旋转前**的坐标：换朝向不该让下拉菜单
        # 里的候选跟着变，也不该让已有的输出尺寸变得越界。
        cameras.append(
            CameraConfig(
                id=camera_id,
                label=str(item.get("label") or "").strip() or camera_id.rsplit("/", 1)[-1],
                backend=backend,
                width=width,
                height=height,
                rotate=rotate,
                mirror=mirror,
                directory=str(item.get("dir") or ""),
                out_width=out_width,
                out_height=out_height,
                fov=_fov(item.get("fov")),
                k1=_coef(item.get("k1")),
                k2=_coef(item.get("k2")),
                k3=_coef(item.get("k3")),
                k4=_coef(item.get("k4")),
                pan_x=_pan(item.get("panX")),
                pan_y=_pan(item.get("panY")),
                scale=_scale(item.get("scale"), width, height, out_width, out_height),
                pitch=_tilt(item.get("pitch"), MAX_PITCH),
                yaw=_tilt(item.get("yaw"), MAX_YAW),
                roll=_tilt(item.get("roll"), MAX_ROLL),
            )
        )
    return cameras


def parse_layers(raw, camera_ids):
    if not raw or not str(raw).strip():
        camera = default_camera()
        return [LayerConfig(id="layer1", name="第一层", camera=camera.id)]
    try:
        items = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError as exc:
        raise ValueError(f"柜层配置不是合法 JSON: {exc}") from exc
    if not isinstance(items, list) or not items:
        raise ValueError("至少要有一层")

    layers = []
    seen = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"第 {index + 1} 层不是一条配置")
        layer_id = str(item.get("id") or f"layer{index + 1}")
        if layer_id in seen:
            raise ValueError(f"层 id 重复: {layer_id}")
        seen.add(layer_id)
        camera = str(item.get("camera") or "")
        if camera not in camera_ids:
            raise ValueError(f"第 {index + 1} 层引用了不存在的摄像头: {camera or '（空）'}")
        layers.append(
            LayerConfig(
                id=layer_id,
                name=str(item.get("name") or "").strip() or f"第 {index + 1} 层",
                camera=camera,
            )
        )
    return layers


def validate(cameras_raw, layers_raw):
    """两份配置合起来能站住吗；不能就报错，不让它落库。"""
    cameras = parse_cameras(cameras_raw)
    parse_layers(layers_raw, {camera.id for camera in cameras})


def _positive(value, fallback):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return fallback
    return number if number > 0 else fallback


def _out_size(value, limit):
    """输出分辨率；0 表示跟采样一样大。比采样还大没有意义，截回去。"""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return min(number, limit) if number > 0 else 0


def _angle(value):
    try:
        number = int(value) % 360
    except (TypeError, ValueError):
        return 0
    return number if number in ANGLES else 0


def _mirror(value):
    text = str(value or "").strip().lower()
    return text if text in MIRRORS else "none"


def _fov(value):
    """对角线视角；0 表示不矫正，超过上限按上限算。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(MAX_FOV, number))


def _coef(value):
    """畸变系数。数值范围交给用户，这里只拒绝非数。"""
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
def _pan(value):
    """画面位置，-1 到 1。越界就截到边上。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(-1.0, min(1.0, number))


def _tilt(value, limit):
    """透视角度，单位度。越界就截到 limit。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(-limit, min(limit, number))


def _scale(value, width, height, out_w, out_h):
    """取景框相对输出分辨率的倍数，1 是 1:1 采样；上限是框铺满画布。"""
    limit = scale_limit(width, height, out_w, out_h)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 1.0
    return max(1.0, min(limit, number)) if number > 0 else 1.0


def scale_limit(width, height, out_w, out_h):
    """画布容得下的最大框：宽高两边都要装得下，取更紧的那个。"""
    return min(
        CANVAS_SCALE * width / (out_w or width),
        CANVAS_SCALE * height / (out_h or height),
    )