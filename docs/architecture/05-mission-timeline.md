# 05 · Mission timeline (setup → search → deliver → land)

**Design-review row 7:** Autonomous Mission Execution & Time Efficiency (30) · **Flight:** fast-completion bonus (50, ≤ 15 min)

Clock: `00:00` = start of the 5-minute setup; `05:00` = mission start (T0). The fast bonus
needs everything finished by `20:00` (T+15:00). Plan target: all drones landed by T+8:30.

```mermaid
gantt
  title Setup and mission (wall clock, mm:ss)
  dateFormat mm:ss
  axisFormat %M:%S
  section Setup (2 people)
    Place drones + power + RTK base       :s1, 00:00, 60s
    Load boundary + auto-plan 6 sectors     :s2, 01:00, 30s
    Upload + read back missions and fences    :s3, 01:30, 40s
    Auto preflight + safety pins out        :s4, 02:10, 80s
    Reserve                                :s5, 03:30, 90s
  section Flight (T0 = 05m00)
    Staggered takeoff and transit          :f1, 05:00, 60s
    Parallel sector search                 :f2, 06:00, 150s
    Kit drops (interleaved)                :f3, 07:00, 180s
    RTL and slot landing                   :f4, 10:00, 210s
    All landed (plan T+8m30s)             :milestone, m1, 13:30, 0s
    Fast-bonus limit (T+15m)              :milestone, m2, 20:00, 0s
```

- **Search is short by design:** 10 ha over 6 drones at a 30 m effective swath and 7 m/s is
  about 2 minutes of sweeping per drone, so most of the clock goes to drops and landing.
- **Drops start before search ends:** the first confirmed survivor is assigned immediately.
- **Bonus guard:** at T+12:00 the Safety Supervisor compares the points still available
  (≤ 20 per remaining drop) with the 50-point bonus and recalls the fleet if the bonus is worth more.
- The detailed budget is in ARCHITECTURE.md §7.

Rendered: [SVG](svg/05-mission-timeline.svg) · [PNG](png/05-mission-timeline.png)
