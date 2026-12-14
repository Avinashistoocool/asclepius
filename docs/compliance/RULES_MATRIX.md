# NIDAR 2026-27 PS1 (RescueSwarm): rules traceability matrix

Sources: the rule book (`rules.txt`, line numbers below) and the PS1 mission brief (`brief.txt`).
The design was checked at **architecture commit `73de8f4`** (ARCHITECTURE.md v0.4, branch
`avinashistoocool-system-architecture-diagrams`). Status: **PASS** means met, **RISK** means met with an
open question or a weak margin, and **FAIL** means not met. Each RISK and FAIL row has a fix. The
**Check** column names the `scripts/rulecheck.py` check that guards the row before each commit.

## Corrections to the kickoff rule facts

The kickoff facts were checked against the text. Most were correct; these needed correcting or tightening:

| Kickoff fact | Rule text | Correction |
|---|---|---|
| "8.14 … single GCS" (as cited in SANJEEVANI.md L24) | 8.13 (L514): single GCS and unified interface. 8.14 (L516-524): the display list | Cite **8.13** for the single GCS. 8.14 is the live feed and display list. |
| Live feed per drone: 8.14 plus annex 1199/1264 | L518, plus annex L1199 and L1264 | Correct. |
| Single GCS = 50 points | Flight scoring | Correct. |
| −50 for any action beyond load/start/abort/recall | Annex 1180, 8.16 (L527), penalty table | Correct. It covers manual waypoint, path, release or tagging actions and resets. 8.16 is the rule; 8.15 is collaboration. |
| Pad 12×12 ft, AUW ≤ 25 kg | 8.10 (L504) / annex 1223; 8.9 (L502) / annex 1157 | Correct. The AUW is the **combined** weight of all drones, including payloads. |
| Zones A ≤ 1 m, B ≤ 2 m, C ≤ 3 m | L697-699 (20 / 14 / 8 points) | Correct. |
| 4.34 allows 2 people at C2; annex 1217 says one operator | 4.34 (L383-386); annex 1217 | Correct, but the two conflict. Design for one operator and ask the organisers. |
| 8.42/8.43 apply only to PS3 | L566-626 (PS3 block) | Correct. For PS1, the BOM requirement comes from **7.5 / 4.25**. |
| (none) | 8.4 / 8.5 / 8.17 | Added: local links only, with no internet, cloud or external network. |
| (none) | 4.41 (L404) | Added: 30 min cap. The fast bonus needs ≤ 15 min (L722). |

## Matrix

| # | Rule (line) | Requirement | Where the design meets it | Status | Check | Fix (RISK/FAIL) |
|---|---|---|---|---|---|---|
| 1 | 8.1 (L481), 8.2 (L482) | Own design; no RTF airframe | ARCHITECTURE §4 fleet, custom frames | PASS | – | – |
| 2 | 8.3 (L486) | Applicable safety and regulatory compliance | ARCHITECTURE §6.1 (RF band), 11-failsafe | RISK | RF-BAND | 5+3 analog VTX at 5658/5695/5880 MHz is outside India's licence-free 5725-5875 MHz band. See the audit (A-1). |
| 3 | 8.4 (L488), 8.5 (L490), 8.17 (L529) | No GSM/LTE/Wi-Fi/internet/cloud; local links only | ARCH D11: localhost-only, cached tiles; 03-comms | PASS (arch) / FAIL (code) | OFFLINE, OFFLINE-DOC | `swarm_lab/dashboard_static/index.html` L88-89 fetches OSM/ArcGIS tiles online. Serve cached tiles from disk via localhost. |
| 4 | 8.8 (L500) | ≥ 2 drones in a coordinated mission | 5+3 and 3+2 presets | PASS | R8.8-DRONES | – |
| 5 | 8.9 (L502), annex 1157 | Combined AUW ≤ 25 kg, including payloads | ARCHITECTURE §7: 16.27 kg (5+3), 11.15 kg (3+2) | PASS | R8.9-AUW | Commit the BOM CSV so the check runs on real masses (row 22). |
| 6 | 8.10 (L504), annex 1223 | Take off and land within the 12×12 ft pad | ARCHITECTURE D-pad sequencing; 11-failsafe | PASS | R8.10-PAD | – |
| 7 | 8.11 (L505) | Autonomous search; detect up to 10 survivors | ARCHITECTURE §3, scouts with YOLO on the GCS | PASS | – | – |
| 8 | 8.12 (L511) | Autonomous kit delivery, 200 g kit | ARCH D8: 0.3 m aim offset, 3 m release | PASS | DROP-ZONE | – |
| 9 | Scoring L697-699 | Zone A ≤ 1 m / B ≤ 2 m / C ≤ 3 m | D8: 0.3 m offset leaves 0.7 m for GNSS and release error | PASS | DROP-ZONE | – |
| 10 | 8.13 (L514), annex | Single GCS, unified operator interface | ARCH: one laptop (D-GCS) | RISK | R8.13-GCS | §6.4 "capture/inference box" fallback. Drop it, or get written OK that it counts as part of one GCS. |
| 11 | 8.14 (L516-524), annex 1199/1264 | Display includes a live camera feed from **each** drone | Walksnail on scouts, analog on deliverers; preset `video:` per drone | PASS / RISK | R8.14-VIDEO | `video.type: none` is allowed behind `--accept-no-video`. Keep the flag off for competition. Bench-test 8 capture cards on one laptop. |
| 12 | 8.15 (L525) | Collaborative allocation and task sharing | Brahma planner, Dhanvantari allocation | PASS | – | – |
| 13 | 8.16 (L527), annex 1180 | No manual waypoint, path, release or tagging action; operator limited to load/start/abort/recall | ARCH D9 | PASS (arch) / FAIL (code) | A1180-CMD | `swarm_lab/dashboard.py` L38 `COMMANDS=("RTL","LOITER","BRAKE","LAND")`. Expose only RECALL and ABORT. |
| 14 | Penalty table | Any system reset costs −50 | Vishnu auto-restart | PASS | A1180-CMD (doc) | – |
| 15 | Annex 1217 vs 4.34 (L383) | One operator supervises via the GCS | ARCH: single operator | RISK | A1217-OPERATOR | An "RC 2.4 GHz safety pilot" is a second person, and using RC is manual (−50). Ask the organisers whether a safety pilot is allowed or required. |
| 16 | 8.18 (L531), penalty −20 | Stay within the boundary | FC fence inset 3-4 m plus 8 m planner keep-out | PASS | – | – |
| 17 | 8.19 (L532) | RTH, comm-loss, low-battery and geofence failsafes | 11-failsafe; FS_OPTIONS; FS_THR_ENABLE | PASS | – | – |
| 18 | 4.41 (L404), L722 | ≤ 30 min; fast bonus ≤ 15 min | Recall at T+14:00, bonus guard at T+12:00 | PASS | R4.41-TIME | – |
| 19 | Penalty −50 | No crash | 11-failsafe, landing sequencing | PASS | – | – |
| 20 | 4.36 (L390) | ≤ 5 min setup | One preset file, one LOAD | PASS | – | Rehearse an 8-drone setup within 5 min. |
| 21 | 4.29-4.32 (L372-378) | Pre-flight inspection | 11-failsafe checklist | PASS | – | – |
| 22 | 7.5 (L473), 4.25 (L359) | BOM plus detailed cost sheet | `NIDAR_drone_design/preliminary_bom.csv` (not in repo) | RISK | R7.5-BOM, R4.25-COST | Commit the BOM CSV (with qty and mass_g columns) and a cost sheet. |
| 23 | 7.4 (L468), 4.21 | Design review deck covers scoring rows | paper/, docs/architecture | PASS | – | – |
| 24 | Brief / user | Everything runs offline on one laptop | ARCH D11 | PASS (arch) / FAIL (code) | OFFLINE | Same fix as row 3. |
| 25 | ARCH D2 / BOM | No companion computer | ARCHITECTURE D2 | PASS (arch) / RISK (paper) | NO-COMPANION | The paper .tex L664 says to "run the detector … on the companion computer". Change it to "on the GCS". |
| 26 | Brief | Unique MAVLink identity per drone | Preset `sysid` 1-8 | PASS | FLEET-SYSID | – |

## How the gate works

```
python scripts/install_hooks.py          # once per clone; the hook is shared by all worktrees
python scripts/rulecheck.py              # check the working tree
python scripts/rulecheck.py --staged     # what the hook runs
python scripts/rulecheck.py --ref <branch-or-sha> [--json]
python -m unittest discover -s tests -p test_rulecheck.py
```

FAIL blocks a commit when it is in a staged file. RISK only warns. To accept a deliberate exception,
add `rulecheck: allow <CHECK-ID> <reason>` on that line.
