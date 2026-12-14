# Narada

**MAVLink link layer.**

One reader thread per radio, SYSID routing, stream rates, commands with ACK/retry. Only module that touches serial.

| Inputs | Outputs |
|---|---|
| radios, `mav.cmd` | `mav.rx.<id>` |

Status: placeholder. Implementation starts once the system architecture is final.
Design: [SANJEEVANI.md](../../docs/software/SANJEEVANI.md).
