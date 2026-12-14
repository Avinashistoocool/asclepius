"""Real MAVLink links (pymavlink): one connection per radio in the fleet YAML, several sysids per radio.

``SANJEEVANI_MAVLINK`` overrides the serial ports, for ArduPilot SITL:
``SANJEEVANI_MAVLINK=tcp:127.0.0.1:5760`` (every radio) or ``r1=tcp:127.0.0.1:5760,r2=udpin:127.0.0.1:14551``.
Only loopback / serial endpoints work: the net guard refuses anything else.
"""
from __future__ import annotations

import logging
import os
import threading
import time

os.environ.setdefault("MAVLINK20", "1")

from pymavlink import mavutil  # noqa: E402

log = logging.getLogger("narada.link")
GCS_SYSID = 255
FAST_MSGS = {"GLOBAL_POSITION_INT": 10.0, "ATTITUDE": 10.0}   # C1
SLOW_MSGS = {"SYS_STATUS": 2.0, "BATTERY_STATUS": 2.0, "GPS_RAW_INT": 2.0, "MISSION_CURRENT": 2.0,
             "VFR_HUD": 2.0, "EKF_STATUS_REPORT": 2.0}
ACK_TIMEOUT_S = 1.0
MODES = mavutil.mode_mapping_byname(mavutil.mavlink.MAV_TYPE_QUADROTOR)
MODE_NAMES = {v: k for k, v in MODES.items()}


def _endpoints(fleet) -> dict[str, tuple[str, int]]:
    over = os.environ.get("SANJEEVANI_MAVLINK", "").strip()
    out = {r.id: (r.port, r.baud) for r in fleet.gcs.radios}
    if over and "=" not in over:
        return {rid: (over, b) for rid, (_p, b) in out.items()}
    for part in filter(None, over.split(",")):
        rid, ep = part.split("=", 1)
        out[rid.strip()] = (ep.strip(), out.get(rid.strip(), ("", 57600))[1])
    return out


class Radio:
    def __init__(self, rid: str, device: str, baud: int, sysids: set[int]):
        self.rid, self.sysids = rid, sysids
        self.conn = mavutil.mavlink_connection(device, baud=baud, source_system=GCS_SYSID, source_component=190,
                                               autoreconnect=True)
        self.lock = threading.Lock()
        self.queue: list[tuple[int, str, dict]] = []
        self.waiters: list[tuple[set[str], int, threading.Event, list]] = []
        self.stop = threading.Event()
        self.rates_set: set[int] = set()
        self.thread = threading.Thread(target=self._rx, daemon=True, name=f"rx-{rid}")
        self.thread.start()

    def _rx(self) -> None:
        last_hb = 0.0
        while not self.stop.is_set():
            now = time.monotonic()
            if now - last_hb > 1.0:
                last_hb = now
                self.conn.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_GCS, mavutil.mavlink.MAV_AUTOPILOT_INVALID,
                                             0, 0, 0)
            m = self.conn.recv_match(blocking=True, timeout=0.1)
            if m is None or m.get_type() == "BAD_DATA":
                continue
            s = m.get_srcSystem()
            if s not in self.sysids or m.get_srcComponent() != 1:
                continue
            name, data = m.get_type(), m.to_dict()
            data.pop("mavpackettype", None)
            if name == "HEARTBEAT":
                data = {"mode": MODE_NAMES.get(m.custom_mode, str(m.custom_mode)),
                        "armed": bool(m.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED),
                        "system_status": m.system_status}
                if s not in self.rates_set:
                    self.rates_set.add(s)
                    self._set_rates(s)
            with self.lock:
                self.queue.append((s, name, data))
                for types, sid, ev, box in self.waiters:
                    if sid == s and name in types and not ev.is_set():
                        box.append(m)
                        ev.set()

    def _set_rates(self, s: int) -> None:
        for name, hz in {**FAST_MSGS, **SLOW_MSGS}.items():
            mid = getattr(mavutil.mavlink, f"MAVLINK_MSG_ID_{name}")
            self.conn.mav.command_long_send(s, 1, mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL, 0, mid,
                                            int(1e6 / hz), 0, 0, 0, 0, 0)

    def drain(self) -> list[tuple[int, str, dict]]:
        with self.lock:
            out, self.queue = self.queue, []
        return out

    def wait(self, sysid: int, types: set[str], send, timeout: float = ACK_TIMEOUT_S):
        ev, box = threading.Event(), []
        entry = (types, sysid, ev, box)
        with self.lock:
            self.waiters.append(entry)
        try:
            send()
            ev.wait(timeout)
            return box[0] if box else None
        finally:
            with self.lock:
                self.waiters.remove(entry)

    def close(self) -> None:
        self.stop.set()
        self.thread.join(1.0)
        self.conn.close()


class MavLink:
    def __init__(self, fleet):
        eps = _endpoints(fleet)
        self.radios: dict[str, Radio] = {}
        self.by_sysid: dict[int, Radio] = {}
        for r in fleet.gcs.radios:
            ids = {d.sysid for d in fleet.drones if d.radio == r.id}
            dev, baud = eps[r.id]
            self.radios[r.id] = Radio(r.id, dev, baud, ids)
            for s in ids:
                self.by_sysid[s] = self.radios[r.id]
        self._latest: dict[int, dict[str, dict]] = {}

    # ------------------------------------------------------------------ telemetry
    def step(self, dt: float) -> None:
        for r in self.radios.values():
            for s, name, data in r.drain():
                self._latest.setdefault(s, {})[name] = data

    def _pick(self, names) -> list[tuple[int, str, dict]]:
        out = []
        for s, msgs in self._latest.items():
            for n in names:
                if n in msgs:
                    out.append((s, n, msgs.pop(n)))
        return out

    def fast(self):
        return self._pick(FAST_MSGS)

    def slow(self):
        return self._pick(("HEARTBEAT", *SLOW_MSGS))

    # ------------------------------------------------------------------ commands
    def _long(self, r: Radio, s: int, cmd: int, *p: float) -> tuple[bool, str]:
        p = list(p) + [0.0] * (7 - len(p))
        ack = r.wait(s, {"COMMAND_ACK"}, lambda: r.conn.mav.command_long_send(s, 1, cmd, 0, *p))
        if ack is None:
            return False, "no COMMAND_ACK"
        if ack.command != cmd:
            return False, f"ack for {ack.command}"
        ok = ack.result == mavutil.mavlink.MAV_RESULT_ACCEPTED
        return ok, "ok" if ok else f"result {ack.result}"

    def command(self, sysid: int, kind: str, a: dict) -> tuple[bool, str]:
        r = self.by_sysid.get(sysid)
        if r is None:
            return False, f"no drone {sysid}"
        L = mavutil.mavlink
        if kind == "SET_MODE":
            mode = str(a["mode"]).upper()
            if mode not in MODES:
                return False, f"unknown mode {mode}"
            return self._long(r, sysid, L.MAV_CMD_DO_SET_MODE, L.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED, MODES[mode])
        if kind == "ARM":
            return self._long(r, sysid, L.MAV_CMD_COMPONENT_ARM_DISARM, 1 if a.get("arm", True) else 0)
        if kind == "TAKEOFF":
            return self._long(r, sysid, L.MAV_CMD_NAV_TAKEOFF, 0, 0, 0, 0, 0, 0, float(a["alt_m"]))
        if kind == "RTL":
            return self._long(r, sysid, L.MAV_CMD_DO_SET_MODE, L.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED, MODES["RTL"])
        if kind == "LAND":
            return self._long(r, sysid, L.MAV_CMD_DO_SET_MODE, L.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED, MODES["LAND"])
        if kind == "SERVO":
            return self._long(r, sysid, L.MAV_CMD_DO_SET_SERVO, int(a["servo"]), int(a["pwm"]))
        if kind == "MISSION_SET_CURRENT":
            return self._long(r, sysid, L.MAV_CMD_DO_SET_MISSION_CURRENT, int(a["seq"]))
        if kind in ("GOTO", "POSITION_TARGET"):
            mask = 0b0000111111111000  # position only
            r.conn.mav.set_position_target_global_int_send(
                0, sysid, 1, L.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT, mask, int(float(a["lat"]) * 1e7),
                int(float(a["lon"]) * 1e7), float(a["alt_m"]), 0, 0, 0, 0, 0, 0, 0, 0)
            return True, "sent"  # no ACK in MAVLink for position targets; progress is seen in telemetry
        if kind == "PARAM_SET":
            name, value = str(a["name"]), float(a["value"])
            got = r.wait(sysid, {"PARAM_VALUE"}, lambda: r.conn.mav.param_set_send(
                sysid, 1, name.encode(), value, L.MAV_PARAM_TYPE_REAL32))
            if got is None or got.param_id.rstrip("\x00") != name:
                return False, "no PARAM_VALUE echo"
            ok = abs(got.param_value - value) < 1e-3
            return ok, f"{name}={got.param_value:g}"
        if kind == "MISSION_UPLOAD":
            return self._upload(r, sysid, a.get("items", []))
        return False, f"unsupported {kind}"

    def _upload(self, r: Radio, s: int, items: list[dict]) -> tuple[bool, str]:
        L = mavutil.mavlink
        home = {"cmd": 16, "lat": items[0]["lat"] if items else 0, "lon": items[0]["lon"] if items else 0, "alt_m": 0}
        # ArduCopter refuses AUTO on the ground unless item 1 is NAV_TAKEOFF ("Missing Takeoff Cmd"); Brahma switches
        # to AUTO right after the GUIDED takeoff ACK, while the copter is still landed.
        takeoff = [{"cmd": L.MAV_CMD_NAV_TAKEOFF, "lat": 0, "lon": 0, "alt_m": items[0].get("alt_m", 0)}] if items else []
        full = [home] + takeoff + list(items)       # seq 0 is home on ArduPilot
        n = len(full)
        sent = r.wait(s, {"MISSION_REQUEST", "MISSION_REQUEST_INT", "MISSION_ACK"},
                      lambda: r.conn.mav.mission_count_send(s, 1, n, 0))
        deadline = time.monotonic() + 10.0
        while sent is not None and time.monotonic() < deadline:
            if sent.get_type() == "MISSION_ACK":
                ok = sent.type == L.MAV_MISSION_ACCEPTED
                return ok, f"{n} items" if ok else f"mission ack {sent.type}"
            it = full[sent.seq]
            cmd = int(it.get("cmd", 16))

            def send(seq=sent.seq, it=it, cmd=cmd):
                r.conn.mav.mission_item_int_send(s, 1, seq, L.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT, cmd, 0, 1,
                                                 0, 0, 0, 0, int(float(it["lat"]) * 1e7), int(float(it["lon"]) * 1e7),
                                                 float(it.get("alt_m", 0)), 0)
            sent = r.wait(s, {"MISSION_REQUEST", "MISSION_REQUEST_INT", "MISSION_ACK"}, send)
        return False, "mission upload timeout"

    def close(self) -> None:
        for r in self.radios.values():
            r.close()
