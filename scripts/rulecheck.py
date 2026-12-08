#!/usr/bin/env python3
"""NIDAR 2026-27 PS1 rule-compliance gate for the Asclepius repository.

Checks the design docs, fleet presets and GCS code against the rule book and the
PS1 mission brief. Stdlib only. Rule references are to the 2026-27 rule book; see
docs/compliance/RULES_MATRIX.md for the full traceability matrix.

Usage:
  python scripts/rulecheck.py            # check the working tree (tracked files)
  python scripts/rulecheck.py --staged   # pre-commit mode: check the index snapshot;
                                         # FAILs in staged files block the commit
  python scripts/rulecheck.py --ref BR   # audit a branch / commit (any FAIL -> exit 1)
  python scripts/rulecheck.py --json     # machine-readable output

Severities: FAIL blocks a commit. RISK is a warning that needs a fix or an organiser
answer. Silence one line with an inline comment: ``rulecheck: allow <CHECK-ID> <reason>``.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass

FAIL, RISK = "FAIL", "RISK"

OPERATOR_COMMANDS = {"LOAD", "START", "ABORT", "RECALL"}  # annex 1180, scoring penalty row
AUW_LIMIT_KG = 25.0          # 8.9, annex 1157
AUW_RISK_KG = 22.5           # less than 10 % margin
ZONE_LIMITS_M = {"A": 1.0, "B": 2.0, "C": 3.0}  # flight scoring L697-699
PAD_FT = 12.0                # 8.10, annex 1223
LICENCE_FREE_MHZ = (5725, 5875)  # India 5.8 GHz licence-exempt band (GSR 1048(E))

TEXT_EXT = {".md", ".py", ".yaml", ".yml", ".html", ".htm", ".js", ".mjs", ".json",
            ".toml", ".cfg", ".ini", ".csv", ".txt", ".tex"}
RUNTIME_EXT = {".py", ".js", ".mjs", ".html", ".htm", ".yaml", ".yml", ".json", ".toml",
               ".cfg", ".ini"}
DESIGN_EXT = {".md", ".tex"}
# Not GCS runtime: the public GitHub Pages site, papers, tests, CI.
NON_RUNTIME_PREFIX = ("docs/", "paper/", "tests/", ".github/")
NON_RUNTIME_FILES = {".zenodo.json", "CITATION.cff", "package.json", "package-lock.json", "codemeta.json"}
# Core design documents: wrong statements here are FAIL, elsewhere RISK.
CORE_DESIGN_PREFIX = ("docs/architecture/", "docs/software/", "paper/", "README.md")
VENDORED = re.compile(r"(^|/)(leaflet|node_modules|vendor|third_party)/|\.min\.(js|css)$|delaunator")
SELF = ("scripts/rulecheck.py", "tests/test_rulecheck.py", "docs/compliance/")
MAX_BYTES = 2_000_000

NEG = re.compile(r"\b(no|not|never|without|none|nothing|zero|moot|cannot|can't|isn't|aren't|"
                 r"don't|doesn't|instead of|rather than|forbid\w*|prohibit\w*|disallow\w*|"
                 r"only one|single|neither|nor|avoid\w*|banned|removed|penalt\w*|costs?\s*[−-]\s*50)\b|[−-]50\b", re.I)
ALLOW = re.compile(r"rulecheck:\s*allow\s+([\w.,\-]+)", re.I)


@dataclass
class Finding:
    check: str
    severity: str
    path: str
    line: int
    message: str
    fix: str
    rule: str = ""

    def fmt(self) -> str:
        loc = f"{self.path}:{self.line}" if self.line else self.path
        rule = f" ({self.rule})" if self.rule else ""
        return f"{self.severity} [{self.check}]{rule} {loc}\n      {self.message}\n      fix: {self.fix}"


def _ext(path: str) -> str:
    return os.path.splitext(path)[1].lower()


def is_runtime(path: str) -> bool:
    base = os.path.basename(path)
    return (_ext(path) in RUNTIME_EXT and not path.startswith(NON_RUNTIME_PREFIX)
            and base not in NON_RUNTIME_FILES
            and not base.startswith("test_") and not VENDORED.search(path))


def is_design(path: str) -> bool:
    return _ext(path) in DESIGN_EXT and not VENDORED.search(path)


def is_core(path: str) -> bool:
    return path.startswith(CORE_DESIGN_PREFIX)


def negated(text: str) -> bool:
    return bool(NEG.search(text))


def allowed(line: str, check: str) -> bool:
    m = ALLOW.search(line)
    return bool(m) and any(c.strip().upper() in (check.upper(), "ALL") for c in m.group(1).split(","))


def clause(line: str, start: int, end: int) -> str:
    """The sentence / table cell around a match, used for negation checks."""
    left = max(line.rfind(c, 0, start) for c in ".;|!?(")
    rights = [i for i in (line.find(c, end) for c in ".;|!?)") if i != -1]
    return line[left + 1:min(rights) if rights else len(line)]


# --------------------------------------------------------------------------- fleet YAML

def yaml_blocks(path: str, text: str):
    """Yield (line_offset, yaml_text) for .yaml files and fenced ```yaml blocks in Markdown."""
    if _ext(path) in (".yaml", ".yml"):
        yield 0, text
        return
    if _ext(path) != ".md":
        return
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if re.match(r"\s*```\s*ya?ml\b", lines[i], re.I):
            j = i + 1
            while j < len(lines) and not lines[j].strip().startswith("```"):
                j += 1
            yield i + 1, "\n".join(lines[i + 1:j])
            i = j
        i += 1


def parse_drones(yaml_text: str):
    """Minimal parser for the fleet schema (`drones:` list). Returns drone dicts or None."""
    lines = yaml_text.splitlines()
    for i, ln in enumerate(lines):
        m = re.match(r"^(\s*)drones:\s*(#.*)?$", ln)
        if not m:
            continue
        base = len(m.group(1))
        items, cur = [], None
        for j in range(i + 1, len(lines)):
            s = lines[j]
            if not s.strip() or s.strip().startswith("#"):
                continue
            ind = len(s) - len(s.lstrip())
            if ind < base or (ind == base and not s.lstrip().startswith("-")):
                break
            if s.lstrip().startswith("-") and (cur is None or ind <= cur["indent"]):
                cur = {"indent": ind, "line": j, "text": s}
                items.append(cur)
            elif cur is not None:
                cur["text"] += "\n" + s
        return [_drone(it) for it in items]
    return None


def _drone(item):
    t = item["text"]
    d = {"line": item["line"], "name": None, "sysid": None, "video": None, "channel": None, "raw": t}
    m = re.search(r"\bname:\s*[\"']?([\w-]+)", t)
    d["name"] = m.group(1) if m else f"drone@{item['line']}"
    m = re.search(r"\bsysid:\s*(\d+)", t)
    d["sysid"] = int(m.group(1)) if m else None
    v = re.search(r"\bvideo:\s*", t)
    if v:
        rest = t[v.end():]
        seg = rest[1:rest.find("}")] if rest.startswith("{") else rest
        m = re.search(r"\btype:\s*[\"']?([\w-]+)", seg)
        d["video"] = m.group(1).lower() if m else None
        m = re.search(r"\bchannel:\s*(\d+)", seg)
        d["channel"] = int(m.group(1)) if m else None
    return d


NO_VIDEO = (None, "none", "off", "null", "false")


def check_fleet(path, text, out):
    for off, block in yaml_blocks(path, text):
        drones = parse_drones(block)
        if drones is None:
            continue
        line0 = off + 1
        if len(drones) < 2:
            out.append(Finding("R8.8-DRONES", FAIL, path, line0, f"fleet has {len(drones)} drone(s)",
                               "PS1 needs at least 2 drones operating together.", "8.8"))
        seen = {}
        for d in drones:
            ln = line0 + d["line"]
            if d["sysid"] is not None:
                if d["sysid"] in seen and not allowed(d["raw"], "FLEET-SYSID"):
                    out.append(Finding("FLEET-SYSID", FAIL, path, ln,
                                       f"{d['name']} reuses sysid {d['sysid']} (also {seen[d['sysid']]})",
                                       "Give every drone a unique SYSID_THISMAV.", "8.13"))
                seen[d["sysid"]] = d["name"]
            if d["video"] in NO_VIDEO and not allowed(d["raw"], "R8.14-VIDEO"):
                what = "has no video source" if d["video"] is None else f"has video.type {d['video']}"
                out.append(Finding("R8.14-VIDEO", RISK, path, ln, f"{d['name']} {what}",
                                   "Rule 8.14 needs a live camera feed from each drone: fit a ~15 g analog "
                                   "camera/VTX.", "8.14 L518"))
            if d["video"] == "analog" and d["channel"] and d["channel"] > 1000 \
                    and not allowed(d["raw"], "RF-BAND"):
                lo, hi = LICENCE_FREE_MHZ
                if not lo <= d["channel"] <= hi:
                    out.append(Finding("RF-BAND", RISK, path, ln,
                                       f"{d['name']} analog VTX at {d['channel']} MHz is outside the "
                                       f"{lo}-{hi} MHz licence-free band",
                                       "Move it into 5725-5875 MHz (above the 5725-5829 Walksnail band: "
                                       "e.g. 5843 / 5865) or get the organisers' written OK.", "8.4, 5.4"))
        if drones and all(d["video"] in NO_VIDEO for d in drones):
            out.append(Finding("R8.14-VIDEO", FAIL, path, line0, "no drone in this fleet has a video feed",
                               "Every drone must stream live video to the GCS (Rule 8.14).", "8.14 L518"))


# --------------------------------------------------------------------------- runtime code

URL = re.compile(r"\b(?:https?|wss?)://([A-Za-z0-9.\-]+)(?::\d+)?[^\s\"'<>)`]*")
LOCAL_HOST = re.compile(r"^(localhost|127\.\d+\.\d+\.\d+|0\.0\.0\.0|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)$")
NAMESPACE_HOST = {"www.w3.org", "www.opengis.net", "schemas.openxmlformats.org", "purl.org",
                  "ns.adobe.com", "earth.google.com", "json-schema.org", "schema.org"}
CMD_TUPLE = re.compile(r"\b(\w*COMMANDS|\w*ACTIONS|ALLOWED_\w+)\s*[:=]\s*[\(\[\{]([^\)\]\}]*)[\)\]\}]")


def check_offline(path, lines, out):
    ext = _ext(path)
    for i, ln in enumerate(lines, 1):
        s = ln.strip()
        if ext == ".py" and s.startswith("#"):
            continue
        if ext in (".js", ".mjs", ".html", ".htm") and s.startswith(("//", "*", "/*", "<!--")):
            continue
        for m in URL.finditer(ln):
            host = m.group(1).lower()
            if LOCAL_HOST.match(host) or host in NAMESPACE_HOST \
                    or "xmlns" in ln[max(0, m.start() - 12):m.start()] or allowed(ln, "OFFLINE"):
                continue
            anchor = bool(re.search(r"<a\b[^>]*$", ln[:m.start()]))
            out.append(Finding("OFFLINE", RISK if anchor else FAIL, path, i,
                               f"runtime {'link' if anchor else 'fetch'} to external host {host}",
                               "Everything must run offline on the single GCS laptop: vendor the asset, or "
                               "serve cached map tiles from disk via localhost.", "8.4, 8.17"))


def check_commands(path, lines, out):
    text = "\n".join(lines)
    for m in CMD_TUPLE.finditer(text):
        verbs = [v.upper() for v in re.findall(r"[\"']([A-Za-z_]+)[\"']", m.group(2))]
        bad = [v for v in verbs if v not in OPERATOR_COMMANDS]
        if not verbs or not bad:
            continue
        line = text.count("\n", 0, m.start()) + 1
        if allowed(lines[line - 1], "A1180-CMD"):
            continue
        out.append(Finding("A1180-CMD", FAIL, path, line,
                           f"{m.group(1)} exposes operator actions {', '.join(bad)} outside "
                           "LOAD/START/ABORT/RECALL",
                           "Expose only RECALL (all RTL) and ABORT (all LAND); anything else is manual "
                           "intervention (-50 each).", "annex 1180, 8.16"))


# --------------------------------------------------------------------------- design docs

DOC_RULES = [
    # (check, regex, severity in core docs, rule, message, fix, negatable)
    ("NO-COMPANION",
     re.compile(r"companion(?!\s+(?:paper|document|doc|note|repo|website|site|report|article))(\s+computer)?|raspberry\s*pi|\bRPi\b|jetson|onboard computer|orange\s*pi|odroid",
                re.I),
     FAIL, "BOM, ARCH D2", "mentions a companion / onboard computer",
     "The design has no companion computer (team BOM): remove it or negate it explicitly.", True),
    ("R8.13-GCS",
     re.compile(r"\b(two|2|second|separate|multiple|another|backup)\s+(GCS|ground control station)s?\b", re.I),
     FAIL, "8.13", "implies more than one GCS",
     "Rule 8.13 and the annex forbid separate GCSs: one laptop, one interface.", True),
    ("R8.13-GCS",
     re.compile(r"capture[/ ]?(inference\s+)?box|inference box|second laptop|mini-?PC", re.I),
     RISK, "8.13", "a second computer at the ground station",
     "Drop it, or get the organisers' written OK that a headless box is part of the single GCS.", True),
    ("A1217-OPERATOR",
     re.compile(r"\b(two|2|second|multiple)\s+operators\b|\bsecond operator\b", re.I),
     FAIL, "annex 1217, 4.34", "implies more than one GCS operator",
     "Annex 1217: no more than one operator supervises the mission through the GCS.", True),
    ("A1180-CMD",
     re.compile(r"\boperator\b[^.|,;]{0,50}\b(restarts?|resets?|reboots?|re-?arms?|swaps?|repositions?|"
                r"re-?uploads?|takes? over|manually|pauses?|retr(?:y|ies))\b", re.I),
     RISK, "annex 1180, 8.16", "operator action beyond LOAD/START/ABORT/RECALL",
     "Any other action costs -50 (manual intervention / reset): automate it.", True),
    ("OFFLINE-DOC",
     re.compile(r"\b(internet|cloud|NTRIP|LTE|GSM|cellular (?:data|network|modem|link)|public wi-?fi|CDN|online map)\b", re.I),
     RISK, "8.4, 8.17", "external network dependency",
     "Rules 8.4 / 8.17 and the offline-laptop requirement: local links and cached assets only.", True),
    ("RULE-CITE",
     re.compile(r"8\.14[^.\n|·]{0,40}single GCS", re.I),
     RISK, "8.13", "single GCS is attributed to Rule 8.14",
     "The single-GCS rule is 8.13; 8.14 is the GCS display list.", False),
]

ZONE_RE = re.compile(r"Zone\s+([ABC])\s*(?:\(|:)?\s*(?:≤|<=|<|within)\s*([\d.]+)\s*m\b", re.I)
AIM_RE = re.compile(r"(aim(?:ing)?\s+(?:offset|tolerance|error)|drop\s+(?:accuracy|error)(?:\s+target)?|"
                    r"\bCEP\b|release\s+accuracy)[^0-9\n|,;]{0,25}?([\d.]+)\s*m\b", re.I)
PAD_RE = re.compile(r"([\d.]+)\s*(?:×|x|\*)\s*([\d.]+)\s*(?:ft|feet)\b[^.\n]{0,15}\bpad"
                    r"|\bpad[^.\n]{0,25}?([\d.]+)\s*(?:×|x|\*)\s*([\d.]+)\s*(?:ft|feet)", re.I)
AUW_RE = re.compile(r"(?:fleet|combined|total)\W{0,4}AUW", re.I)
KG_RE = re.compile(r"(≤|<=|<|/\s*)?\**\s*([\d.]+)\s*\**\s*kg\b", re.I)
RECALL_RE = re.compile(r"recall[^.\n|]{0,20}?T\+(\d{1,2}):(\d{2})", re.I)


def _num(s: str) -> float:
    return float(s.strip(".") or 0)


def check_docs(path, lines, out):
    core = is_core(path)
    for i, ln in enumerate(lines, 1):
        for check, rx, sev, rule, msg, fix, negatable in DOC_RULES:
            for m in rx.finditer(ln):
                ctx = clause(ln, m.start(), m.end())
                if i > 1 and ln.lstrip().startswith(ctx.strip()):
                    # sentence wrapped from the previous line: include its last clause
                    prev = lines[i - 2]
                    ctx = prev[max(prev.rfind(c) for c in ".;|!?") + 1:] + " " + ctx
                if negatable and negated(ctx):
                    continue
                if allowed(ln, check):
                    continue
                out.append(Finding(check, sev if core else RISK, path, i,
                                   f"{msg}: \"{ln.strip()[:110]}\"", fix, rule))
                break
        for m in ZONE_RE.finditer(ln):
            z, v = m.group(1).upper(), _num(m.group(2))
            if abs(v - ZONE_LIMITS_M[z]) > 1e-6 and not allowed(ln, "DROP-ZONE"):
                out.append(Finding("DROP-ZONE", FAIL, path, i, f"Zone {z} stated as ≤ {v} m",
                                   f"Zone {z} is ≤ {ZONE_LIMITS_M[z]} m (scoring L697-699).", "Flight scoring"))
        for m in AIM_RE.finditer(ln):
            v = _num(m.group(2))
            if allowed(ln, "DROP-ZONE"):
                continue
            if v > ZONE_LIMITS_M["A"]:
                out.append(Finding("DROP-ZONE", FAIL, path, i, f"{m.group(1)} {v} m is outside Zone A (≤ 1 m)",
                                   "Target Zone A: aim offset + expected error must stay ≤ 1 m.", "Flight scoring"))
            elif v > 0.5:
                out.append(Finding("DROP-ZONE", RISK, path, i,
                                   f"{m.group(1)} {v} m leaves < 0.5 m for GNSS / release error",
                                   "Keep the aim offset ≤ 0.3-0.5 m so Zone A (≤ 1 m) survives drift.",
                                   "Flight scoring"))
        for m in PAD_RE.finditer(ln):
            a, b = (_num(x) for x in (m.group(1, 2) if m.group(1) else m.group(3, 4)))
            if (a, b) != (PAD_FT, PAD_FT) and not allowed(ln, "R8.10-PAD"):
                out.append(Finding("R8.10-PAD", FAIL, path, i, f"pad stated as {a:g} × {b:g} ft",
                                   "The take-off / landing pad is 12 × 12 ft.", "8.10, annex 1223"))
        if AUW_RE.search(ln) and not allowed(ln, "R8.9-AUW"):
            for m in KG_RE.finditer(ln):
                v = _num(m.group(2))
                before = ln[max(0, m.start() - 25):m.start()].lower()
                if m.group(1) or abs(v - AUW_LIMIT_KG) < 1e-6 or "margin" in before:
                    continue
                if v > AUW_LIMIT_KG:
                    out.append(Finding("R8.9-AUW", FAIL, path, i, f"fleet AUW {v} kg > 25 kg",
                                       "Combined AUW incl. payloads must be ≤ 25 kg.", "8.9, annex 1157"))
                elif v > AUW_RISK_KG:
                    out.append(Finding("R8.9-AUW", RISK, path, i, f"fleet AUW {v} kg is within 10 % of 25 kg",
                                       "Keep ≥ 10 % margin for scale-vs-estimate error.", "8.9"))
        for m in RECALL_RE.finditer(ln):
            mins = int(m.group(1)) + int(m.group(2)) / 60
            if allowed(ln, "R4.41-TIME"):
                continue
            if mins >= 30:
                out.append(Finding("R4.41-TIME", FAIL, path, i, f"recall at T+{m.group(1)}:{m.group(2)} ≥ 30 min",
                                   "Missions are capped at 30 min (4.41).", "4.41"))
            elif mins > 15:
                out.append(Finding("R4.41-TIME", RISK, path, i,
                                   f"recall at T+{m.group(1)}:{m.group(2)} misses the 15 min fast bonus",
                                   "Recall by T+14:00 to keep the 50-point fast bonus.", "Flight scoring"))


# --------------------------------------------------------------------------- BOM

def check_bom(path, text, out):
    if _ext(path) != ".csv" or not re.search(r"bom|weight|mass|auw", os.path.basename(path), re.I):
        return
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return
    head = [h.lower() for h in rows[0]]
    mcol = next((k for k, h in enumerate(head) if re.search(r"mass|weight", h)), None)
    if mcol is None:
        return
    qcol = next((k for k, h in enumerate(head) if re.search(r"\b(qty|quantity|count)\b", h)), None)
    scale = 1.0 if "kg" in head[mcol] else 0.001  # grams unless the header says kg
    total = 0.0
    for r in rows[1:]:
        try:
            mass = float(r[mcol].replace(",", "").split()[0])
            qty = float(r[qcol]) if qcol is not None and r[qcol].strip() else 1.0
        except (ValueError, IndexError):
            continue
        total += mass * qty * scale
    if total > AUW_LIMIT_KG:
        out.append(Finding("R8.9-AUW", FAIL, path, 0, f"BOM mass sums to {total:.2f} kg > 25 kg",
                           "Combined AUW incl. payloads must be ≤ 25 kg.", "8.9"))
    elif total > AUW_RISK_KG:
        out.append(Finding("R8.9-AUW", RISK, path, 0, f"BOM mass sums to {total:.2f} kg (< 10 % margin)",
                           "Keep ≥ 10 % margin.", "8.9"))


# --------------------------------------------------------------------------- architecture drift

# Parameters frozen by docs/architecture/ARCHITECTURE.md v0.4 (commit 73de8f4), section 3 D-table.
# key regex (matched against a normalised identifier) -> (min, max, decision)
ARCH_SPEC = [
    (r"fence_margin_m", 3.0, 4.0, "D6 FC fence inset 3-4 m"),
    (r"keep_?out_m", 8.0, 8.0, "D6 planner keep-out 8 m"),
    (r"aim_?offset(_m)?", 0.0, 0.3, "D8 aim offset 0.3 m"),
    (r"release_?(alt|agl|height)(_m)?", 2.5, 3.5, "D8 release at ~3 m AGL"),
    (r"align(ment)?_?timeout(_s)?", 10.0, 10.0, "D8 10 s align timeout"),
    (r"recall_?(at|time|t)(_s)?", 840.0, 840.0, "D10 recall at T+14:00 (840 s)"),
    (r"bonus_?guard(_s)?", 720.0, 720.0, "D10 bonus guard at T+12:00 (720 s)"),
    (r"(pose|position|attitude)_?(rate|hz)(_hz)?", 10.0, 10.0, "D14 pose at 10 Hz"),
    (r"status_?(rate|hz)(_hz)?", 2.0, 2.0, "D14 status at 2 Hz"),
    (r"search_?alt(itude)?(_m)?", 25.0, 25.0, "D5 scout search at 25 m"),
    (r"search_?speed(_ms|_mps)?", 7.0, 7.0, "D5 scout search at 7 m/s"),
    (r"yolo_?(imgsz|input|size)(_px)?", 640.0, 1280.0, "D16 YOLO at 1280 px or 640 px tiles"),
]
ASSIGN = re.compile(r"^\s*([A-Za-z_][\w]*)\s*(?::\s*[\w\[\], ]+)?\s*[:=]\s*(-?\d+(?:\.\d+)?)\b")
YAML_KV = re.compile(r"\b([A-Za-z_][\w]*)\s*:\s*(-?\d+(?:\.\d+)?)\b")
VELOCITY_ALIGN = re.compile(r"SET_POSITION_TARGET_(GLOBAL|LOCAL)_\w*[^\n]{0,120}\b(vx|vy|velocity)\b", re.I)


def _spec(name):
    n = name.lower()
    for rx, lo, hi, why in ARCH_SPEC:
        if re.fullmatch(rx, n):
            return lo, hi, why
    return None


def check_drift(path, lines, out):
    """Code / presets that contradict the frozen architecture decisions are FAIL."""
    ext = _ext(path)
    for i, ln in enumerate(lines, 1):
        code = ln.split("#", 1)[0] if ext in (".py", ".yaml", ".yml", ".toml", ".cfg", ".ini") else ln
        pairs = [ASSIGN.match(code)] if ext == ".py" else list(YAML_KV.finditer(code))
        for m in pairs:
            if not m:
                continue
            spec = _spec(m.group(1))
            if not spec or allowed(ln, "ARCH-DRIFT"):
                continue
            lo, hi, why = spec
            v = float(m.group(2))
            if not lo - 1e-9 <= v <= hi + 1e-9:
                out.append(Finding("ARCH-DRIFT", FAIL, path, i, f"{m.group(1)} = {m.group(2)} contradicts {why}",
                                   "Match ARCHITECTURE.md v0.4 (73de8f4), or change the architecture first.",
                                   "ARCH " + why.split()[0]))
        if ext == ".py" and VELOCITY_ALIGN.search(code) and not allowed(ln, "ARCH-DRIFT"):
            out.append(Finding("ARCH-DRIFT", FAIL, path, i, "velocity-based position target",
                               "D8 aligns with position targets only (type mask ignores velocity).", "ARCH D8"))


# --------------------------------------------------------------------------- driver

def check_file(path: str, text: str) -> list:
    out: list = []
    if path.startswith(SELF) or VENDORED.search(path):
        return out
    lines = text.splitlines()
    check_fleet(path, text, out)
    check_bom(path, text, out)
    if is_runtime(path):
        check_offline(path, lines, out)
        check_drift(path, lines, out)
        if _ext(path) == ".py":
            check_commands(path, lines, out)
    if is_design(path):
        check_docs(path, lines, out)
    return out


def check_repo(paths) -> list:
    """Repository-level deliverable checks (RISK only, never block)."""
    out = []
    names = [p.lower() for p in paths]
    if not any(re.search(r"bom[^/]*\.(csv|xlsx|ods)$", n) for n in names):
        out.append(Finding("R7.5-BOM", RISK, ".", 0, "no BOM file (bom*.csv / .xlsx) in the repository",
                           "Commit the BOM (NIDAR_drone_design/preliminary_bom.csv) so AUW is checked "
                           "automatically; 7.5 needs BOM + cost sheet.", "7.5, 4.25"))
    if not any("cost" in n for n in names):
        out.append(Finding("R4.25-COST", RISK, ".", 0, "no cost sheet in the repository",
                           "The business review needs a cost sheet (4.25, 7.5).", "4.25, 7.5"))
    return out


def git(*args, cwd=None, inp=None) -> bytes:
    return subprocess.run(["git", *args], cwd=cwd, input=inp, capture_output=True, check=True).stdout


def read_blobs(specs, cwd=None) -> dict:
    """Read many blobs with one `git cat-file --batch`. specs: '<rev>:<path>' (rev '' = index)."""
    if not specs:
        return {}
    data = git("cat-file", "--batch", cwd=cwd, inp=("\n".join(specs) + "\n").encode())
    res, pos = {}, 0
    for spec in specs:
        nl = data.index(b"\n", pos)
        header = data[pos:nl].split()
        pos = nl + 1
        if len(header) < 3 or header[1] != b"blob":
            continue
        size = int(header[2])
        res[spec.split(":", 1)[1]] = data[pos:pos + size]
        pos += size + 1
    return res


def list_paths(mode, ref, cwd=None):
    if mode == "ref":
        out = git("ls-tree", "-r", "--name-only", "-z", ref, cwd=cwd)
    else:
        out = git("ls-files", "-z", cwd=cwd)
    return [p for p in out.decode("utf-8", "replace").split("\0") if p]


def load(mode, ref, paths, cwd=None) -> dict:
    paths = [p for p in paths if _ext(p) in TEXT_EXT]
    if mode == "worktree":
        root = git("rev-parse", "--show-toplevel", cwd=cwd).decode().strip()
        files = {}
        for p in paths:
            fp = os.path.join(root, p)
            if os.path.isfile(fp) and os.path.getsize(fp) <= MAX_BYTES:
                with open(fp, "rb") as fh:
                    files[p] = fh.read()
    else:
        files = read_blobs([f"{ref if mode == 'ref' else ''}:{p}" for p in paths], cwd=cwd)
    return {p: b.decode("utf-8", "replace") for p, b in files.items() if len(b) <= MAX_BYTES}


def run(mode="worktree", ref=None, cwd=None, block_all=False):
    paths = list_paths(mode, ref, cwd)
    files = load(mode, ref, paths, cwd)
    findings = [f for p, t in sorted(files.items()) for f in check_file(p, t)]
    findings += check_repo(paths)
    if mode == "staged" and not block_all:
        staged = set(p for p in git("diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR",
                                    cwd=cwd).decode().split("\0") if p)
        blocking = [f for f in findings if f.severity == FAIL and f.path in staged]
    else:
        blocking = [f for f in findings if f.severity == FAIL]
    return findings, blocking


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--staged", action="store_true", help="check the index (pre-commit hook mode)")
    g.add_argument("--ref", help="audit a branch / commit instead of the working tree")
    ap.add_argument("--all", action="store_true", help="with --staged, also block on FAILs in unchanged files")
    ap.add_argument("--json", action="store_true", help="JSON output")
    ap.add_argument("-q", "--quiet", action="store_true", help="print only FAILs and the summary")
    a = ap.parse_args(argv)
    mode = "staged" if a.staged else "ref" if a.ref else "worktree"
    try:
        findings, blocking = run(mode, a.ref, block_all=a.all)
    except subprocess.CalledProcessError as e:
        print(f"rulecheck: git failed: {e.stderr.decode(errors='replace').strip()}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps({"mode": mode, "ref": a.ref, "findings": [asdict(f) for f in findings],
                          "blocking": len(blocking)}, indent=2, ensure_ascii=False))
        return 1 if blocking else 0
    for f in sorted(findings, key=lambda f: (f.severity != FAIL, f.path, f.line)):
        if not a.quiet or f.severity == FAIL:
            print(f.fmt())
    nf = sum(f.severity == FAIL for f in findings)
    nr = sum(f.severity == RISK for f in findings)
    target = f"ref {a.ref}" if a.ref else mode
    print(f"\nrulecheck ({target}): {nf} FAIL, {nr} RISK, {len(blocking)} blocking.")
    if blocking:
        print("Commit blocked: fix the FAILs above, or mark a deliberate exception inline with\n"
              "  'rulecheck: allow <CHECK-ID> <reason>'. See docs/compliance/RULES_MATRIX.md.")
        return 1
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
