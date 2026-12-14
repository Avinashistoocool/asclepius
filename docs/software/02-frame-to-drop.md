# 02 — Data flow: frame to drop

From one video frame to a released kit. All steps are automatic; the operator never acts.

```mermaid
flowchart TD
  A["Garuda grab thread<br/>latest frame only, t_capture"] --> B["Garuda detector<br/>YOLO 1280 px / 2×2 tiles, mask OSD"]
  B --> C["Kala<br/>t_frame = t_capture − delay<br/>interpolate 10 Hz pose"]
  C -->|MAVLink gap| C2["Kala OSD OCR<br/>backup pose"]
  C --> D["Garuda geotag<br/>ray-cast to ground, sigma_m"]
  C2 --> D
  D --> E["Brahma Survivor DB<br/>gate ≤3 m, ≥2 hits → CONFIRMED"]
  E --> F["Dhanvantari<br/>Hungarian: bays × survivors"]
  F --> G["Narada<br/>GUIDED goto, ACK"]
  G --> H["Hover at 3 m<br/>nadir re-tag (Garuda)"]
  H --> I["Dhanvantari align<br/>SET_POSITION_TARGET, 0.3 m aim offset"]
  I -->|"aligned or 10 s timeout"| J["Narada<br/>DO_SET_SERVO release"]
  J --> K["Brahma<br/>Task DONE, Survivor DELIVERED"]
  K --> F
  K --> L["Sanjaya<br/>kit status updated"]
```

Rendered: [SVG](svg/02-frame-to-drop.svg) · [PNG](png/02-frame-to-drop.png)
