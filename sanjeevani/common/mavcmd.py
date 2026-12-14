"""Client side of ``mav.cmd``: one REQ to Narada's ROUTER per command.

Only Vishnu (prio 0), Brahma (1) and Dhanvantari (2) may call this; contract.validate enforces it.

Args per kind (Narada implements them for radios and for the simulator):

============== ===========================================================
SET_MODE       ``mode``: "AUTO" / "GUIDED" / "LOITER" / "RTL" / "LAND"
ARM            ``arm``: bool
TAKEOFF        ``alt_m``
MISSION_UPLOAD ``items``: [{cmd, lat, lon, alt_m}] (cmd 16 waypoint, 20 RTL)
MISSION_SET_CURRENT ``seq``
GOTO / POSITION_TARGET ``lat, lon, alt_m``
SERVO          ``servo, pwm``
PARAM_SET      ``name, value``
RTL / LAND     none
============== ===========================================================
"""
from __future__ import annotations

import itertools
import os

import zmq

from . import bus
from . import contract as C

_ids = itertools.count(1)


def send(ctx: zmq.Context, src: str, sysid: int, kind: str, args: dict | None = None,
         timeout_s: float = 3.0) -> dict:
    """Send one command and wait for Narada's result; returns {ok, detail, ...} (ok False on timeout)."""
    req_id = f"{src}-{os.getpid()}-{next(_ids)}"
    msg = C.make(C.MAV_CMD, src, sysid=sysid, kind=kind, args=dict(args or {}), prio=C.MAV_CMD_PRIORITY[src],
                 req_id=req_id)
    resp = bus.request(ctx, C.MAV_ENDPOINT, msg, int(timeout_s * 1000))
    if resp is None:
        return {"req_id": req_id, "sysid": sysid, "kind": kind, "ok": False, "detail": "narada timeout"}
    return resp
