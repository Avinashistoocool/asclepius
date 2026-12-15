"""Cross-platform radio ports: plain, per-OS map, USB serial auto-detect, macOS tty -> cu."""
import time
from types import SimpleNamespace as NS

import pytest

from sanjeevani.common import serialports as sp
from sanjeevani.common.config import Radio, load_fleet
from sanjeevani.narada import link

PORTS = [NS(device="/dev/tty.usbserial-A1", serial_number="A10K1234"), NS(device="COM7", serial_number="B2")]


def test_plain_and_per_os():
    assert sp.resolve("COM5", platform="win32", ports=[]) == "COM5"
    m = {"windows": "COM5", "darwin": "/dev/cu.usbserial-R1", "linux": "/dev/ttyUSB0"}
    assert sp.resolve(m, platform="win32", ports=[]) == "COM5"
    assert sp.resolve(m, platform="darwin", ports=[]) == "/dev/cu.usbserial-R1"
    assert sp.resolve(m, platform="linux", ports=[]) == "/dev/ttyUSB0"
    assert sp.resolve({"windows": "COM5"}, platform="darwin", ports=[]) == ""


def test_macos_tty_becomes_cu():
    assert sp.resolve("/dev/tty.usbserial-X", platform="darwin", ports=[]) == "/dev/cu.usbserial-X"
    assert sp.resolve("/dev/ttyUSB0", platform="linux", ports=[]) == "/dev/ttyUSB0"


def test_usb_serial_wins_when_plugged_in():
    assert sp.resolve("COM5", "a10k1234", platform="darwin", ports=PORTS) == "/dev/cu.usbserial-A1"
    assert sp.resolve("auto", "B2", platform="win32", ports=PORTS) == "COM7"
    assert sp.resolve("COM5", "ZZZ", platform="win32", ports=PORTS) == "COM5"
    assert sp.resolve("auto", "ZZZ", platform="win32", ports=PORTS) == ""


def test_radio_schema():
    assert Radio(id="r1", port="COM5").port == "COM5"
    assert Radio(id="r1", usb_serial="A1").port == "auto"
    with pytest.raises(Exception):
        Radio(id="r1")
    with pytest.raises(Exception):
        Radio(id="r1", port={"beos": "x"})


@pytest.mark.parametrize("plat,want", [("win32", "COM5"), ("darwin", "/dev/cu.usbserial-R1"),
                                       ("linux", "/dev/ttyUSB0")])
def test_presets_resolve_on_every_os(monkeypatch, plat, want):
    monkeypatch.delenv("SANJEEVANI_MAVLINK", raising=False)
    monkeypatch.setattr(sp.sys, "platform", plat)
    monkeypatch.setattr(sp, "_comports", lambda: [])
    for preset in ("config/presets/3p2.yaml", "config/presets/5p3.yaml"):
        eps = link._endpoints(load_fleet(preset))
        assert eps["r1"][0] == want
        assert all(dev for dev, _b in eps.values())
        assert sp.per_os(load_fleet(preset).drones[0].video.capture) is not None


# --- missing hardware must never crash-loop the stack ------------------------------------------------------------

def test_present_checks_device_node_and_comports(tmp_path):
    assert sp.present("tcp:127.0.0.1:5760", "darwin")
    assert not sp.present("", "darwin")
    assert not sp.present(str(tmp_path / "cu.usbserial-R1"), "darwin")
    (tmp_path / "cu.usbserial-R1").write_text("")
    assert sp.present(str(tmp_path / "cu.usbserial-R1"), "darwin")
    ports = [NS(device="COM7", serial_number="X")]
    assert sp.present("COM7", "windows", ports) and sp.present("\\\\.\\com7", "windows", ports)
    assert not sp.present("COM9", "windows", ports)


def test_resolve_quiet_with_usb_serial_not_plugged():
    assert sp.resolve("auto", usb_serial="ABC", platform="darwin", ports=[], quiet=True) == ""


def test_missing_radio_keeps_retrying_and_reports_not_found(monkeypatch):
    monkeypatch.setattr(link, "RECONNECT_S", 0.05)
    r = link.Radio("r1", "/dev/cu.usbserial-NOPE-sanjeevani", 57600, {1})
    try:
        deadline = time.monotonic() + 2.0
        while r.status != "not_found" and time.monotonic() < deadline:
            time.sleep(0.02)
        assert r.status == "not_found"
        time.sleep(0.2)
        assert r.thread.is_alive() and not r.up.is_set()
        assert r.link_problem(1) == "radio r1 not found"
    finally:
        r.stop.set()
        r.thread.join(1.0)
