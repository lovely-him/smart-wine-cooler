"""枚举板上的 USB 摄像头，给设置页当候选。

**身份用 by-path，名字用 by-id。**

- `/dev/videoNN` 会随插拔和重启变号，存下来下次就指错设备
- `/dev/v4l/by-id` 靠序列号命名；同型号摄像头烧的是同一个序列号时只能存在一条
  链接，另一台会被顶掉——按它枚举，数量就比实物少
- `/dev/v4l/by-path` 按 USB 端口命名，插几台就是几条；代价是换个口就得重选
- 设备掉了但 udev 没来得及清链接时，链接会指向已经不存在的节点——这种断链必须丢掉，
  否则界面上会出现一个点开就失败的“设备”
- 同一个摄像头的 `-video-index1` 是元数据节点，能打开但永远不出帧
- by-path 里还混着板载内部节点（rkisp / hdmirx / rkcif），不是摄像头
"""

import os
import re
from pathlib import Path

BY_ID = Path("/dev/v4l/by-id")
BY_PATH = Path("/dev/v4l/by-path")
SUFFIX = "-video-index0"


def label_of(name):
    if name.startswith("usb-"):
        name = name[len("usb-") :]
    if name.endswith(SUFFIX):
        name = name[: -len(SUFFIX)]
    return name.replace("_", " ")


def port_of(node):
    """USB 端口号，形如 `3-1.3`。取不到就退回节点名。"""
    link = Path(f"/sys/class/video4linux/{Path(node).name}/device")
    if not link.exists():
        return Path(node).name
    return link.resolve().parent.name or Path(node).name


def model_of(node):
    """sysfs 里的设备名，取冒号前那段（`USB HD Camera: USB HD Camera`）。

    同型号两台可能显示同一个名字——区分靠端口，不靠名字。
    """
    path = Path(f"/sys/class/video4linux/{Path(node).name}/name")
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return text.split(":", 1)[0].strip()


def _by_id_names(by_id):
    """解析后的节点 → 可读名。同型号重名时谁覆盖谁无所谓，名字只用于显示。"""
    names = {}
    if not by_id.is_dir():
        return names
    for entry in by_id.glob(f"*{SUFFIX}"):
        names[os.path.realpath(entry)] = label_of(entry.name)
    return names


def _is_usb(name):
    return "-usb-" in name or "-usbv2-" in name


def _port_key(port):
    return tuple(int(chunk) for chunk in re.findall(r"\d+", port))


def list_cameras(by_path=None, by_id=None):
    by_path = Path(by_path or BY_PATH)
    if not by_path.is_dir():
        return []

    names = _by_id_names(Path(by_id or BY_ID))
    found = []
    seen = set()
    for entry in sorted(by_path.glob(f"*{SUFFIX}")):
        if not _is_usb(entry.name):
            continue
        if not os.path.exists(entry):
            continue
        node = os.path.realpath(entry)
        if node in seen:
            continue
        seen.add(node)
        port = port_of(node)
        found.append(
            {
                "path": str(entry),
                "label": f"{model_of(node) or names.get(node) or Path(node).name} ({port})",
                "_port": _port_key(port),
            }
        )

    found.sort(key=lambda item: item["_port"])
    for item in found:
        del item["_port"]
    return found
