"""Cross-platform serial port names for the per-drone telemetry radios (and per-OS capture sources).

A fleet YAML radio ``port`` may be

* a plain string (``COM5``, ``/dev/cu.usbserial-A10K1234``, ``tcp:127.0.0.1:5760``), used as is;
* a per-OS map ``{windows: COM5, darwin: /dev/cu.usbserial-r1, linux: /dev/ttyUSB0}``;
* ``auto`` with ``usb_serial``: the port whose USB serial number matches, found with pyserial's list_ports.

``usb_serial`` also wins over a plain or per-OS port when that radio is plugged in, so one preset works on
Windows and macOS: the FTDI/CP210x serial number printed on ``python -m serial.tools.list_ports -v`` is the same
on both. On macOS the ``/dev/tty.*`` node blocks on open until carrier detect; the ``/dev/cu.*`` call-out node
is the right one, so tty names are rewritten to cu.
"""
from __future__ import annotations

import logging
import os
import sys
from typing import Any, Iterable

log = logging.getLogger(__name__)

OS_KEYS = ("windows", "darwin", "linux")


def os_key(platform: str | None = None) -> str:
    p = platform or sys.platform
    if p.startswith("win"):
        return "windows"
    if p == "darwin":
        return "darwin"
    return "linux"


def per_os(value: Any, platform: str | None = None) -> Any:
    """``value`` itself, or its entry for this OS when it is a ``{windows:, darwin:, linux:}`` map (None if absent)."""
    if isinstance(value, dict):
        return value.get(os_key(platform))
    return value


def cu_name(dev: str, platform: str | None = None) -> str:
    if os_key(platform) == "darwin" and dev.startswith("/dev/tty."):
        return "/dev/cu." + dev[len("/dev/tty."):]
    return dev


def _comports() -> Iterable[Any]:
    try:
        from serial.tools import list_ports
    except ImportError:  # pragma: no cover - pyserial is a hard requirement
        return []
    try:
        return list(list_ports.comports())
    except Exception as e:  # noqa: BLE001 - a broken USB enumeration must not stop the stack
        log.warning("cannot list serial ports: %s", e)
        return []


def find_by_serial(usb_serial: str, platform: str | None = None, ports: Iterable[Any] | None = None) -> str | None:
    want = usb_serial.strip().lower()
    for p in _comports() if ports is None else ports:
        sn = (getattr(p, "serial_number", None) or "").strip().lower()
        if sn and sn == want:
            return cu_name(p.device, platform)
    return None


def resolve(port: Any, usb_serial: str | None = None, platform: str | None = None,
            ports: Iterable[Any] | None = None, quiet: bool = False) -> str:
    """The device to open for one radio on this OS ('' when nothing fits: the radio then keeps retrying).

    ``quiet`` skips the warnings: a radio's retry loop calls this every second until it is plugged in.
    """
    if usb_serial:
        found = find_by_serial(usb_serial, platform, ports)
        if found:
            return found
    dev = per_os(port, platform)
    if dev in (None, "", "auto"):
        if quiet:
            pass
        elif usb_serial:
            log.warning("radio with USB serial %s is not plugged in", usb_serial)
        else:
            log.warning("radio port %r has no entry for %s", port, os_key(platform))
        return ""
    return cu_name(str(dev), platform)

NET_PREFIXES = ("tcp:", "tcpin:", "udp:", "udpin:", "udpout:", "udpbcast:")
FIX_HINT = ("plug the radio in, or fix its port / usb_serial in the fleet YAML "
            "(macOS: ls /dev/cu.* ; any OS: python -m serial.tools.list_ports -v)")


def present(dev: str, platform: str | None = None, ports: Iterable[Any] | None = None) -> bool:
    """True when serial device ``dev`` exists now. Checked before opening: opening a missing port can block.

    Network endpoints always count as present. POSIX checks the device node; Windows asks the port list.
    """
    if not dev:
        return False
    if dev.startswith(NET_PREFIXES):
        return True
    if os_key(platform) == "windows":
        names = {str(getattr(p, "device", "")).upper() for p in (_comports() if ports is None else ports)}
        name = dev.upper()
        return (name[4:] if name.startswith("\\\\.\\") else name) in names
    return os.path.exists(dev)
