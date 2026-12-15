# tests/

SANJEEVANI unit and integration tests (pytest). Run from the repo root:

    python -m pytest -q

| File | Covers |
|---|---|
| `test_contract.py` | command allowlist (LOAD/START/ABORT/RECALL), message schemas, loopback endpoints, bus round-trip, fleet presets |
| `test_core_logic.py` | Brahma state machine guards, search end at N / count uncertain, `not_ready` reasons, sim battery, LOAD/START args, delivery role gate and post-drop action, no lawnmower auto-select, Kala pose interpolation, Garuda sim detector |
| `test_narada_links.py` | `--sitl` precheck (serial preset / refused port), one dead radio not stalling the others |
| `test_smriti_db.py` | SQLite migrations and the Smriti DAO (frames, detections, geotags, tasks, drops, events) |
| `test_shmring.py` | Garuda frame ring layout shared with the desktop app |
| `test_sanjaya_web.py` | web server: local-only Host, X-Sanjaya header, command allowlist, path traversal, offline tiles |
| `test_offline.py` | network guard blocks non-loopback connects/DNS/URL fetches; no external URL in runtime code |
| `test_vishnu_lifecycle.py` | fresh run dir per launch, `--resume`, busy-port fail-fast with PID, restart backoff, no restart on "SITL not running", process-tree kill |
| `test_rulecheck.py` | the rule-compliance gate |

The full-stack sim mission (`python -m sanjeevani --sim`) is exercised by hand for now; SITL, replay and chaos
tests (SANJEEVANI.md §10) and the bench tests are still pending. The planner tests stay in `swarm_lab/`.
