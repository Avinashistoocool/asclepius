# 01 — SANJEEVANI module / process graph

Each box is one OS process. Arrows are ZeroMQ topics; the frame path uses shared memory. Vishnu (root) spawns and watches every process.

```mermaid
flowchart TB
  subgraph AIR["Fleet (N drones, ArduCopter)"]
    FC["FCs + telemetry radios"]
    VTX["Walksnail / analog VTX"]
  end
  subgraph GCS["SANJEEVANI on one GCS laptop"]
    PR["Vishnu root<br/>launcher + watchdog + ZMQ proxy"]
    NA["Narada<br/>MAVLink link layer"]
    CAP["Garuda capture<br/>1 per camera"]
    DET["Garuda detector<br/>YOLO 1280 + geotag"]
    KA["Kala<br/>frame-pose sync"]
    BR["Brahma<br/>state store + phases"]
    VK["Vishwakarma<br/>planner"]
    HA["Dhanvantari<br/>Hungarian + drop"]
    VI["Vishnu safety<br/>failsafes, RTL"]
    CG["Smriti<br/>logs + replay"]
    SA["Sanjaya<br/>operator UI"]
  end
  FC <-->|serial| NA
  VTX -->|VRX → USB capture| CAP
  CAP -->|shm frames| DET
  NA -->|mav.rx pose| KA
  KA -->|kala.pose| DET
  DET -->|garuda.det| BR
  VK -->|plan.missions| NA
  BR -->|state.*| HA
  BR -->|state.*| SA
  HA -->|mav.cmd prio 2| NA
  VI -->|mav.cmd prio 0| NA
  SA -->|ui.cmd LOAD/START/ABORT/RECALL| BR
  BR -.->|all topics| CG
  PR -.->|spawn / restart| BR
```

Rendered: [SVG](svg/01-modules.svg) · [PNG](png/01-modules.png)
