"""SANJEEVANI bus contract: endpoints, topics, message schemas and the operator command API.

This module is the stable interface between SANJEEVANI processes and every front end (the Sanjaya web app
and the PySide6 desktop app in ``sanjeevani/sanjaya/desktop/``). Human-readable reference: CONTRACT.md.

Wire format
-----------
* PUB/SUB frames are two-part ZeroMQ messages: ``[topic (utf-8), msgpack(payload)]``.
* Every payload is a dict with the envelope keys ``schema_version``, ``topic``, ``src``, ``t`` and ``seq``
  plus the body fields listed in :data:`SCHEMAS` for its topic.
* Request/reply (commands) uses REQ/DEALER -> ROUTER with one msgpack dict each way.

Compatibility: fields may be added within a ``SCHEMA_VERSION``; renaming or removing a field, or changing
its meaning, bumps ``SCHEMA_VERSION``. Readers must ignore unknown fields.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any, Mapping

SCHEMA_VERSION = 1

# --------------------------------------------------------------------------- endpoints (loopback only)
HOST = "127.0.0.1"
PORT_BASE = int(os.environ.get("SANJEEVANI_PORT_BASE", "5550"))  # moves the four bus ports together (test stacks)
PUB_ENDPOINT = f"tcp://{HOST}:{PORT_BASE}"   # publishers connect here (Vishnu proxy XSUB side)
SUB_ENDPOINT = f"tcp://{HOST}:{PORT_BASE + 1}"   # subscribers connect here (Vishnu proxy XPUB side)
CMD_ENDPOINT = f"tcp://{HOST}:{PORT_BASE + 2}"   # operator commands -> Brahma ROUTER (LOAD/START/ABORT/RECALL)
MAV_ENDPOINT = f"tcp://{HOST}:{PORT_BASE + 3}"   # mav.cmd requests -> Narada ROUTER (ACK / NACK)
SANJAYA_HTTP = (HOST, 8080)           # Sanjaya web app

# --------------------------------------------------------------------------- topics
MAV_RX = "mav.rx."               # + sysid, e.g. mav.rx.3
MAV_CMD = "mav.cmd"
MAV_CMD_RESULT = "mav.cmd.result"
GARUDA_DET = "garuda.det"
GARUDA_FRAME = "garuda.frame"    # shm notify: (cam, slot, seq, t_capture)
GARUDA_VIDEO = "garuda.video"    # per-drone video health
KALA_POSE = "kala.pose"
KALA_DELAY = "kala.delay"
STATE_MISSION = "state.mission"
STATE_DRONES = "state.drones"
STATE_SURVIVORS = "state.survivors"
STATE_TASKS = "state.tasks"
DHANVANTARI_TASK = "dhanvantari.task"
VISHNU_ALERT = "vishnu.alert"
UI_CMD = "ui.cmd"                # accepted operator commands, republished by Brahma
PLAN_MISSIONS = "plan.missions"
SYS_HB = "sys.hb"
SYS_HEALTH = "sys.health"
SYS_EVENT = "sys.event"          # free-form module events (restart, warnings) for Smriti/UI log

# --------------------------------------------------------------------------- enums
MISSION_PHASES = ("SETUP", "READY", "SEARCH", "DELIVER", "RECALL", "DONE")
DRONE_STATES = ("IDLE", "SEARCH", "TRANSIT", "ALIGN", "DROP", "RTL", "LANDED", "LOST")
SURVIVOR_STATUS = ("CANDIDATE", "CONFIRMED", "ASSIGNED", "DELIVERED", "REJECTED")
TASK_KINDS = ("DROP_OWN", "DELIVER")
TASK_STATES = ("PENDING", "ACTIVE", "ALIGNING", "RELEASED", "DONE", "FAILED", "CANCELLED")
POSE_SOURCES = ("MAVLINK", "OSD")
ALERT_LEVELS = ("INFO", "WARN", "ERROR", "CRITICAL")
ROLES = ("scout", "deliverer", "hunter-dropper")
VIDEO_TYPES = ("walksnail-hd", "analog", "none")

# Operator command API (annex 1180): these four and nothing else.
COMMANDS = ("LOAD", "START", "ABORT", "RECALL")
COMMANDS_AFTER_START = ("ABORT", "RECALL")
# Optional search-end args on LOAD / START: stop searching once this many survivors are confirmed, unless the
# operator marks the count uncertain (then search until the whole area is covered).
SEARCH_ARGS = ("survivors_expected", "count_uncertain")

# mav.cmd senders and their priority (lower wins). Nothing else may command a drone.
EXIT_NO_SITL = 78   # Narada --sitl found no SITL to talk to: Vishnu stops the stack instead of restarting it
EXIT_CONFIG = 78    # same code (EX_CONFIG): the fleet YAML is unreadable/invalid; the child prints why on stderr
MAV_CMD_PRIORITY = {"vishnu": 0, "brahma": 1, "dhanvantari": 2}
MAV_CMD_KINDS = ("SET_MODE", "ARM", "TAKEOFF", "MISSION_UPLOAD", "MISSION_SET_CURRENT", "GOTO",
                 "POSITION_TARGET", "SERVO", "PARAM_SET", "RTL", "LAND")

# --------------------------------------------------------------------------- message schemas
# topic (exact, or prefix ending in '.') -> {field: type or tuple of types}. Envelope keys are implicit.
_N = (int, float)
_ON = (int, float, type(None))
SCHEMAS: dict[str, dict[str, Any]] = {
    MAV_RX: {"sysid": int, "msg": str, "data": dict},
    MAV_CMD: {"sysid": int, "kind": str, "args": dict, "prio": int, "req_id": str},
    MAV_CMD_RESULT: {"req_id": str, "sysid": int, "kind": str, "ok": bool, "detail": str},
    GARUDA_DET: {"sysid": int, "cam_seq": int, "t_capture": _N, "t_frame": _N, "bbox": list, "conf": _N,
                 "cls": str, "pose_src": str, "lat": _ON, "lon": _ON, "sigma_m": _ON, "purpose": str},
    GARUDA_FRAME: {"sysid": int, "cam": str, "slot": int, "seq": int, "t_capture": _N, "shm": str,
                   "width": int, "height": int},
    GARUDA_VIDEO: {"sysid": int, "ok": bool, "fps": _N, "last_frame_age_s": _ON},
    KALA_POSE: {"sysid": int, "t_frame": _N, "lat": _N, "lon": _N, "alt_rel_m": _N, "roll": _N,
                "pitch": _N, "yaw": _N, "pose_src": str, "gap_ms": _N},
    KALA_DELAY: {"sysid": int, "delay_ms": _N, "drift_ms": _N, "source": str},
    STATE_MISSION: {"phase": str, "preset": str, "t_start": _ON, "clock_s": _ON, "boundary": (list, type(None)),
                    "warnings": list, "not_ready": list, "progress": dict},
    STATE_DRONES: {"drones": list},
    STATE_SURVIVORS: {"survivors": list},
    STATE_TASKS: {"tasks": list},
    DHANVANTARI_TASK: {"tid": int, "sid": int, "sysid": int, "bay": int, "kind": str, "state": str, "cost": _ON},
    VISHNU_ALERT: {"level": str, "sysid": (int, type(None)), "code": str, "text": str},
    UI_CMD: {"cmd": str, "args": dict, "req_id": str, "operator": str},
    PLAN_MISSIONS: {"missions": list},
    SYS_HB: {"proc": str, "pid": int},
    SYS_HEALTH: {"procs": list},
    SYS_EVENT: {"level": str, "text": str, "data": dict},
}

# Row shapes inside the state.* lists (documented in CONTRACT.md; validated by validate_state_rows).
DRONE_ROW = {"sysid": int, "name": str, "role": str, "state": str, "mode": str, "armed": bool, "lat": _ON,
             "lon": _ON, "alt_rel_m": _ON, "heading_deg": _ON, "battery_pct": _ON, "link_ok": bool,
             "video_type": str, "video_ok": bool, "kits_left": int, "sector_id": (int, type(None)),
             "task_tid": (int, type(None))}
SURVIVOR_ROW = {"sid": int, "lat": _N, "lon": _N, "sigma_m": _N, "n_hits": int, "status": str,
                "first_seen": _N, "found_by": (int, type(None)), "delivered_by": (int, type(None))}
TASK_ROW = {"tid": int, "sid": int, "sysid": int, "bay": int, "kind": str, "state": str, "cost": _ON,
            "t_assigned": _N, "t_release": _ON}


class ContractError(ValueError):
    """A message or command does not match the contract."""


def schema_for(topic: str) -> dict[str, Any]:
    if topic in SCHEMAS:
        return SCHEMAS[topic]
    for key, schema in SCHEMAS.items():
        if key.endswith(".") and topic.startswith(key):
            return schema
    raise ContractError(f"unknown topic {topic!r}")


def _check(fields: Mapping[str, Any], schema: Mapping[str, Any], where: str) -> None:
    for name, kind in schema.items():
        if name not in fields:
            raise ContractError(f"{where}: missing field {name!r}")
        value = fields[name]
        if isinstance(value, bool) and kind in (int, _N, _ON):
            raise ContractError(f"{where}: field {name!r} must be numeric, got bool")
        if not isinstance(value, kind):
            raise ContractError(f"{where}: field {name!r} has type {type(value).__name__}")


_seq = 0


def make(topic: str, src: str, **body: Any) -> dict[str, Any]:
    """Build and validate a bus payload for ``topic`` sent by process ``src``."""
    global _seq
    _seq += 1
    msg = {"schema_version": SCHEMA_VERSION, "topic": topic, "src": src, "t": time.time(), "seq": _seq, **body}
    validate(msg)
    return msg


def validate(msg: Mapping[str, Any]) -> None:
    for key in ("schema_version", "topic", "src", "t", "seq"):
        if key not in msg:
            raise ContractError(f"missing envelope key {key!r}")
    if msg["schema_version"] != SCHEMA_VERSION:
        raise ContractError(f"schema_version {msg['schema_version']} != {SCHEMA_VERSION}")
    topic = msg["topic"]
    _check(msg, schema_for(topic), topic)
    if topic == MAV_CMD:
        if msg["kind"] not in MAV_CMD_KINDS:
            raise ContractError(f"mav.cmd kind {msg['kind']!r} not allowed")
        if msg["src"] not in MAV_CMD_PRIORITY or MAV_CMD_PRIORITY[msg["src"]] != msg["prio"]:
            raise ContractError(f"mav.cmd from {msg['src']!r} with prio {msg['prio']} is not allowed")
    if topic == UI_CMD and msg["cmd"] not in COMMANDS:
        raise ContractError(f"command {msg['cmd']!r} not in {COMMANDS}")
    if topic == STATE_MISSION and msg["phase"] not in MISSION_PHASES:
        raise ContractError(f"unknown phase {msg['phase']!r}")
    if topic == VISHNU_ALERT and msg["level"] not in ALERT_LEVELS:
        raise ContractError(f"unknown alert level {msg['level']!r}")
    if topic == GARUDA_DET and msg["pose_src"] not in POSE_SOURCES:
        raise ContractError(f"unknown pose_src {msg['pose_src']!r}")


def validate_state_rows(msg: Mapping[str, Any]) -> None:
    rows = {STATE_DRONES: ("drones", DRONE_ROW), STATE_SURVIVORS: ("survivors", SURVIVOR_ROW),
            STATE_TASKS: ("tasks", TASK_ROW)}.get(msg["topic"])
    if rows:
        key, schema = rows
        for i, row in enumerate(msg[key]):
            _check(row, schema, f"{msg['topic']}[{i}]")


# --------------------------------------------------------------------------- command API
@dataclass(frozen=True)
class Command:
    """Operator command request sent to CMD_ENDPOINT. The reply is a :class:`CommandReply` dict."""
    cmd: str
    args: dict
    req_id: str
    operator: str = "sanjaya"

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": SCHEMA_VERSION, "cmd": self.cmd, "args": dict(self.args),
                "req_id": self.req_id, "operator": self.operator}

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Command":
        if d.get("schema_version") != SCHEMA_VERSION:
            raise ContractError("command schema_version mismatch")
        cmd = d.get("cmd")
        if cmd not in COMMANDS:
            raise ContractError(f"command {cmd!r} not in {COMMANDS}")
        args = d.get("args") or {}
        if not isinstance(args, dict):
            raise ContractError("args must be a dict")
        if cmd == "LOAD" and not isinstance(args.get("boundary"), list):
            raise ContractError("LOAD needs args.boundary: [[lat, lon], ...] (>= 3 points)")
        if cmd == "LOAD" and len(args["boundary"]) < 3:
            raise ContractError("LOAD boundary needs at least 3 points")
        allowed = {"LOAD": {"boundary", *SEARCH_ARGS}, "START": set(SEARCH_ARGS)}.get(cmd, set())
        extra = set(args) - allowed
        if extra:
            raise ContractError(f"{cmd} does not take {sorted(extra)}" if allowed else f"{cmd} takes no arguments")
        n = args.get("survivors_expected")
        if n is not None and (isinstance(n, bool) or not isinstance(n, int) or n < 1):
            raise ContractError("survivors_expected must be an integer >= 1")
        u = args.get("count_uncertain")
        if u is not None and not isinstance(u, bool):
            raise ContractError("count_uncertain must be true or false")
        return cls(cmd, args, str(d.get("req_id") or ""), str(d.get("operator") or "sanjaya"))


def reply(req_id: str, ok: bool, detail: str = "", phase: str | None = None) -> dict[str, Any]:
    """CommandReply: {schema_version, req_id, ok, detail, phase}."""
    return {"schema_version": SCHEMA_VERSION, "req_id": req_id, "ok": ok, "detail": detail, "phase": phase}
