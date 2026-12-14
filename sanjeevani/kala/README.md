# Kala

**Frame-to-pose time sync.**

Per-chain delay calibration (LED blink), MAVLink pose ring-buffer interpolation, drift check, OSD OCR backup.

| Inputs | Outputs |
|---|---|
| `mav.rx.*`, shm frames | `kala.pose`, `kala.delay` |

Status: placeholder. Implementation starts once the system architecture is final.
Design: [SANJEEVANI.md](../../docs/software/SANJEEVANI.md).
