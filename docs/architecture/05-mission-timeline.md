# 05 · Mission timeline (setup → search → deliver → land)

**Design-review row 7:** Autonomous Mission Execution & Time Efficiency (30) · **Flight:** fast-completion bonus (50, ≤ 15 min)

Clock: `00:00` = start of the 5-minute setup; `05:00` = mission start (T0). The fast bonus needs
everything finished by `20:00` (T+15:00). Plan target (preset 5+3): all 8 drones landed by T+9:00; preset 3+2 lands by about T+11:00.

```mermaid
gantt
  title Setup and mission (wall clock, mm:ss)
  dateFormat mm:ss
  axisFormat %M:%S
  section Setup (2 people)
    Place drones + power + video RX check      :s1, 00:00, 75s
    LOAD boundary + Vishwakarma plans sectors     :s2, 01:15, 30s
    Upload + read back missions and fences  :s3, 01:45, 45s
    Brahma preflight + Kala LED delay calib      :s4, 02:30, 80s
    Reserve                                 :s5, 03:50, 70s
  section Scouts S1-S5
    Takeoff and transit                     :a1, 05:00, 60s
    Sector search + first-find drop         :a2, 06:00, 180s
    RTL and slot landing                    :a3, 09:00, 120s
  section Deliverers D1-D3
    Takeoff to staging loiter               :b1, 05:20, 40s
    Standby at staging                      :b2, 06:00, 90s
    Remaining kit drops                     :b3, 07:30, 180s
    RTL and slot landing                    :b4, 10:30, 150s
  section Milestones
    All landed (plan T+9m)                  :milestone, m1, 14:00, 0s
    Fast-bonus limit (T+15m)                :milestone, m2, 20:00, 0s
```

- **Search:** 10 ha over 5 scouts at a 30 m effective swath and 7 m/s is about 95 s of sweeping
  each. With turns and the first-find drop (~40 s), each scout is done by about T+4:00.
- **Deliveries start before the search ends.** A deliverer leaves staging as soon as a survivor is
  confirmed and assigned. The staging point is at the field centre, so any survivor is under ~200 m
  away (~25 s flight).
- **Landing is staggered by type:** scouts land first in their own slots while the deliverers
  are still working. Vishnu's landing sequencer then brings drones down one at a time on staggered `RTL_ALT` layers (C11).
- **Bonus guard:** at T+12:00 Vishnu (safety) compares the points still available
  (≤ 20 per remaining drop) with the 50-point bonus and recalls the fleet if the bonus is worth more.
- The detailed budget is in ARCHITECTURE.md §9. Everything in the setup column runs on the one offline GCS laptop; no step needs a network.

Rendered: [SVG](svg/05-mission-timeline.svg) · [PNG](png/05-mission-timeline.png)
