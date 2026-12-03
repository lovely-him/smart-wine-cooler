"""摄像头枚举：身份按物理口（by-path），名字取 by-id 或 sysfs。

同型号摄像头烧的是同一个序列号，by-id 只能留一条链接——按它枚举，数量会少。
"""

import os

from server.vision import devices


def _link(root, name, target):
    (root / name).symlink_to(target)


def _prepare(tmp_path, monkeypatch, entries, names=(), ports=None):
    path_dir = tmp_path / "by-path"
    id_dir = tmp_path / "by-id"
    for folder in (path_dir, id_dir):
        folder.mkdir()

    def node_for(target):
        node = tmp_path / "dev" / os.path.basename(target)
        node.parent.mkdir(parents=True, exist_ok=True)
        node.touch()
        return node

    for name, target in entries:
        _link(path_dir, name, node_for(target))
    for name, target in names:
        _link(id_dir, name, node_for(target))
    port_map = {os.path.basename(key): value for key, value in (ports or {}).items()}
    monkeypatch.setattr(
        devices, "port_of", lambda node: port_map.get(os.path.basename(node), "0-0")
    )
    monkeypatch.setattr(devices, "model_of", lambda node: "USB HD Camera")
    return path_dir, id_dir


def test_lists_only_video_index0(tmp_path, monkeypatch):
    by_path, by_id = _prepare(
        tmp_path,
        monkeypatch,
        [("platform-xhci-usb-0:1.2:1.0-video-index0", "/dev/video25"),
         ("platform-xhci-usb-0:1.2:1.0-video-index1", "/dev/video26")],
    )

    found = devices.list_cameras(by_path, by_id)

    assert [os.path.basename(item["path"]) for item in found] == [
        "platform-xhci-usb-0:1.2:1.0-video-index0"
    ]


def test_usbv2_duplicate_link_is_deduped(tmp_path, monkeypatch):
    by_path, by_id = _prepare(
        tmp_path,
        monkeypatch,
        [("platform-xhci-usb-0:1.2:1.0-video-index0", "/dev/video25"),
         ("platform-xhci-usbv2-0:1.2:1.0-video-index0", "/dev/video25")],
    )

    found = devices.list_cameras(by_path, by_id)

    assert len(found) == 1
    assert os.path.basename(found[0]["path"]).startswith("platform-xhci-usb-0")


def test_platform_nodes_are_ignored(tmp_path, monkeypatch):
    by_path, by_id = _prepare(
        tmp_path,
        monkeypatch,
        [("platform-rkcif-mipi-lvds2-video-index0", "/dev/video0"),
         ("platform-fdee0000.hdmirx-controller-video-index0", "/dev/video20")],
    )

    assert devices.list_cameras(by_path, by_id) == []


def test_same_serial_cameras_are_both_listed(tmp_path, monkeypatch):
    """两台同型号序列号相同：by-id 只留一条，by-path 两条都要出来。"""
    by_path, by_id = _prepare(
        tmp_path,
        monkeypatch,
        [("platform-xhci-usb-0:1.2:1.0-video-index0", "/dev/video25"),
         ("platform-xhci-usb-0:1.3:1.0-video-index0", "/dev/video23")],
        names=[("usb-Generic_USB_HD_Camera_200910120001-video-index0", "/dev/video25")],
        ports={"/dev/video25": "3-1.2", "/dev/video23": "3-1.3"},
    )

    found = devices.list_cameras(by_path, by_id)

    assert [item["label"] for item in found] == [
        "USB HD Camera (3-1.2)",
        "USB HD Camera (3-1.3)",
    ]


def test_label_falls_back_to_by_id_name(tmp_path, monkeypatch):
    """sysfs 取不到型号时才用 by-id 的可读名。"""
    by_path, by_id = _prepare(
        tmp_path,
        monkeypatch,
        [("platform-xhci-usb-0:1.2:1.0-video-index0", "/dev/video25")],
        names=[("usb-Some_Cam_X-video-index0", "/dev/video25")],
    )
    monkeypatch.setattr(devices, "model_of", lambda node: "")

    assert devices.list_cameras(by_path, by_id)[0]["label"] == "Some Cam X (0-0)"


def test_candidates_are_sorted_by_port(tmp_path, monkeypatch):
    by_path, by_id = _prepare(
        tmp_path,
        monkeypatch,
        [("platform-xhci-usb-0:1.10:1.0-video-index0", "/dev/video30"),
         ("platform-xhci-usb-0:1.2:1.0-video-index0", "/dev/video25")],
        ports={"/dev/video25": "3-1.2", "/dev/video30": "3-1.10"},
    )

    labels = [item["label"] for item in devices.list_cameras(by_path, by_id)]

    assert labels == ["USB HD Camera (3-1.2)", "USB HD Camera (3-1.10)"]


def test_dead_link_is_skipped(tmp_path, monkeypatch):
    """设备掉了但 udev 没清链接时，链接会指向已不存在的节点——这种不能算候选。"""
    by_path = tmp_path / "by-path"
    by_id = tmp_path / "by-id"
    for folder in (by_path, by_id):
        folder.mkdir()
    _link(by_path, "platform-xhci-usb-0:1.4:1.0-video-index0", tmp_path / "gone")
    monkeypatch.setattr(devices, "port_of", lambda node: "0-0")

    assert devices.list_cameras(by_path, by_id) == []


def test_no_directory_returns_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(devices, "port_of", lambda node: "0-0")
    assert devices.list_cameras(tmp_path / "nope", tmp_path / "nope2") == []
