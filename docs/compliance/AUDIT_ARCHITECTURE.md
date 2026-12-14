# Architecture compliance audit

Rule-compliance gate audit of the frozen architecture and the branches built on it, against the NIDAR 2026-27
rule book and the PS1 mission brief. Requirement-by-requirement detail is in [RULES_MATRIX.md](RULES_MATRIX.md).

| Ref | Commit | Automatic | Notes |
|---|---|---|---|
| avinashistoocool-system-architecture-diagrams (architecture, final) | `73de8f4` | 4 FAIL, 12 RISK | plus 4 manual RISKs |
| avinashistoocool-papers-technical-report-update | `2177465` | 3 FAIL, 12 RISK | paper consistent with v0.4 |
| avinashistoocool-repo-restructure-db-gcs | `843641d` | 4 FAIL, 15 RISK | no architecture drift found |

Reproduce:

```
python scripts/rulecheck.py --ref 73de8f485fe7c80a9dd5aa58a870dbd5c36f9d6a
python scripts/rulecheck.py --ref 2177465
python scripts/rulecheck.py --ref avinashistoocool-repo-restructure-db-gcs
```

Since coding started, **code or presets that contradict the architecture at `73de8f4` are FAIL** (check
`ARCH-DRIFT`: fence inset 3-4 m, keep-out 8 m, aim offset ≤ 0.3 m, release ~3 m, 10 s align timeout, recall 840 s,
bonus guard 720 s, pose 10 Hz, status 2 Hz, search 25 m @ 7 m/s, YOLO 640-1280 px, position-not-velocity targets).

## 1. Architecture @ 73de8f4

### FAIL

| # | Where | Rule | Problem | Fix |
|---|---|---|---|---|
| F1 | paper/Asclepius_Technical_Report.tex:664 | ARCH D2, BOM | Future-work list says "run the detector … on the companion computer"; D2 says no companion computer. | Reword to "on the GCS GPU" (already done on the papers branch at 2177465 — merge it). |
| F2 | swarm_lab/dashboard.py:38 | annex 1180, 8.16 | `COMMANDS = ("RTL","LOITER","BRAKE","LAND")` — operator actions beyond LOAD/START/ABORT/RECALL cost −50 each. | Replace with LOAD/START/ABORT/RECALL (ABORT/RECALL map to RTL/LAND internally); remove LOITER/BRAKE buttons, or move swarm_lab to a `legacy/`/sim-only path excluded from the competition build. |
| F3 | swarm_lab/dashboard_static/index.html:88-89 | 8.4, 8.17, offline requirement | Online OSM and ArcGIS tile URLs; the GCS must run offline. | Serve pre-downloaded tiles from localhost (MBTiles/`file://` tile dir) or the field image only. |

### RISK

| # | Where | Rule | Problem | Fix |
|---|---|---|---|---|
| R1 | ARCHITECTURE.md:168, 245, 252, 262 | 8.13 | "capture/inference box" wording could read as a second ground computer (single GCS = 50 pts). | State explicitly that capture cards plug into the one GCS laptop and there is no second computer; or drop the word "box". |
| R2 | SANJEEVANI.md:24 | 8.13 | Cites Rule 8.14 for the single GCS; single GCS is 8.13 (8.14 is the live feed). | Change citation to 8.13. |
| R3 | SANJEEVANI.md:124-126 (and repo `config/presets/5p3.yaml:18-20`) | 8.3/8.4 (applicable licences) | Analog deliverer VTX at 5658 and 5695 MHz are below 5.725 GHz; 5880 MHz is above 5.875 GHz. | See §1.1. |
| R4 | swarm_lab/ARDUPILOT.md:159, swarm_lab/DASHBOARD.md:31 | ARCH D2 | Mentions a companion computer. | Reword or mark as not used in the competition build. |
| R5 | repo | 7.5, 4.25 | No BOM / cost sheet in repo (AUW and cost cannot be checked automatically). | Add `docs/bom/*.csv` with mass per item; rulecheck will sum it. |

Manual RISKs (not machine-checkable):

| # | Where | Rule | Problem | Fix |
|---|---|---|---|---|
| M1 | ARCHITECTURE safety-pilot RC (2.4 GHz); paper L74/104/160 | annex 1217 vs 4.34; 8.16 | An RC safety pilot is effectively a second operator, and any RC input is a manual action (−50). | Keep RC as a safety requirement only if organisers mandate it; get written confirmation that a standby safety pilot does not count as a second operator; never touch sticks during a scoring run. |
| M2 | ARCHITECTURE §6.1/§6.4 | 8.14 | 5 Walksnail links at 10 MHz plus 8 USB capture cards on one laptop are unproven. | Bench test all 8 feeds simultaneously on the GCS laptop (USB bandwidth, latency, YOLO throughput) before freeze. |
| M3 | `--accept-no-video` flag | 8.14 | Lets a drone fly without a live feed. | Keep, but require it per-drone and log it; rulecheck flags `video: none` as RISK and all-none as FAIL. |
| M4 | SANJEEVANI.md:172-173 | — | Says the architecture docs will be aligned "in a follow-up"; stale now that v0.4 is final. | Delete the sentence. |

### 1.1 RF-band verdict (analog deliverer VTX below 5.725 GHz)

**RISK, not FAIL.** The rule book has no frequency rule; 8.3 requires general regulatory compliance (applicable
licences, L1094). India's licence-exempt 5.8 GHz band is **5.725-5.875 GHz** (GSR 1048(E)). D1 = 5658 MHz and
D2 = 5695 MHz are below it, D3 = 5880 MHz is above it. Walksnail at 10 MHz occupies ~5725-5829 MHz, which is why
the analog channels were pushed out. Fix options (pick one):

1. Move analog to **5843 and 5865 MHz** (inside the band, clear of Walksnail); there is room for only two, so
2. give the third deliverer Walksnail too, or fly the 3+2 preset (all Walksnail, PASS); or
3. run Walksnail in narrower mode to free spectrum; or
4. obtain written approval from the organisers for the out-of-band channels.

### PASS (selected)

- D2 no companion computer; detection on the GCS GPU.
- D9 operator actions LOAD/START/RECALL/ABORT only; Vishnu auto-restart, no reset.
- D11 offline / localhost only.
- D6 FC fence inset 3.5 m + planner keep-out 8 m.
- D8 aim offset 0.3 m, release ~3 m, position targets.
- D10 recall T+14:00, bonus guard T+12:00, sequenced landing on the 12×12 ft pad.
- D14 pose 10 Hz; D15 FS_OPTIONS continue AUTO on GCS loss.
- AUW 16.27 kg (5+3) and 11.15 kg (3+2), within 25 kg.
- Live feed (8.14) planned for every drone.

## 2. Papers @ 2177465

- **FAIL**: F2, F3 (same swarm_lab code). F1 is already fixed here (L664 reworded; "companion paper" at
  L50/519/607 refers to a paper, OK).
- **RISK**: R1 (ARCHITECTURE.md is still v0.3 at this ref: L106/165/171/180), R2, R3, R4, R5, M1 (L74/104/160).
- Paper vs v0.4: consistent — fleet AUW ~16.3 kg (L119); Walksnail 5.725-5.829 GHz, ≤3 channels at 20 MHz,
  analog outside the Walksnail band (L131-139; do not claim the analog channels are licence-free); Rule 8.14 cited
  correctly for live feed (L139); fence 3.5 m / keep-out 8 m (L324); only ABORT/RECALL after start, recall T+14:00
  (L365-366); 0.3 m offset, 3 m release, 10 s timeout (L403-405); position targets (L400-401); 10 Hz pose;
  865-867 MHz telemetry; offline (L162); FS_OPTIONS continue (L781-782).
- Check: L764 `m_fence = 30 m` circle fence is the exporter's FENCE_RADIUS; make sure the text does not present it
  as the D6 field fence.

## 3. Repo restructure @ 843641d

- **FAIL**: F1 (tex:664 inherited from base; merge the papers branch), F2, F3.
- **RISK**: R1-R5; R3 also in `config/presets/5p3.yaml:18-20` (analog 5658/5695/5880).
- **Architecture drift: none.** `config/presets/5p3.yaml` has fence_margin_m 3.5 and keepout_m 8.0; 3p2.yaml is
  all Walksnail; every drone has a video source; sysids unique. `sanjeevani/*` are stubs so far.
  `swarm_lab/ardupilot_export.py` `FENCE_MARGIN = 2` is ArduPilot's altitude fence margin, not the D6 inset (not flagged).
