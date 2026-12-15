# Fastest EV routes with charging stops under battery constraints

Project report · Initial comparison and follow-up tests on landmark routes

## Initial findings

Which roads should an electric vehicle take, where should it stop, and how much should it charge to arrive as early as possible? We combined South Korea’s OpenStreetMap (OSM) road network with charging station data from Korea Electric Power Corporation (KEPCO). We modeled a Kia Ray EV on 120 distinct trips, testing zero wait and ten simulated wait scenarios (seeds 1–10) across 1,738 cases.

On a candidate graph that allowed multiple charging stops, standard A\* matched Dijkstra’s minimum travel time in every case while expanding **84.6% fewer states**. Greedy Best-First matched that minimum in **61.2%** of cases and arrived **4 min 57 s** later on average. All three searches faced the same road and charging constraints. Their search priorities affected both the quality of the route and the work needed to find it. [Raw results for the multi-stop comparison](experiments/multistop-algorithm-comparison.json)

## Follow-up tests on landmark routes

In 781 of the original 1,738 cases, the selected plan included multiple charging stops. These covered **71 directed trips × 11 wait conditions** on one regional graph, each starting at 13% state of charge (SoC). Median query times were 20.88 ms for standard A\* and 1.61 ms for incremental charging A\*. To test how well the findings carried over, we built two more candidate networks in southwestern Korea and along the east coast. We varied the charging model, the available roads, and the way queues changed over time.

### Arrival reserve and charging taper

We held energy efficiency at 5.1 km/kWh. We tested a 5% minimum arrival SoC at intermediate stations where the vehicle actually charged. We also tested a charging curve that reduced the vehicle’s power limit as the battery filled. The limit was 37 kW up to 80% SoC, 25 kW from 80% to 90%, and 15 kW above 90%. These limits were assumptions for a sensitivity test. In each band we used the lower of the vehicle limit and the charger rating. We summed charging time across the bands and counted the queue only once per visit in which charging began.

| Settings for the original 781 multi-stop cases | Standard A\* plans reaching an intermediate station at 0% | Incremental charging A\* plans charging to 100% at an intermediate station |
| --- | ---: | ---: |
| Constant power, 0% intermediate reserve | 781 | 781 |
| 5% intermediate reserve only | 0 | 781 |
| Taper only | 781 | 16 |
| 5% intermediate reserve and taper | 0 | 0 |

Dijkstra and both A\* variants returned the same minimum trip time and stop count in all 3,124 runs across the four settings. With both constraints enabled, 613 trips took longer than in the original model. Across all 781 cases, the median increase was about 2 min 12 s.

The incremental method expanded more states than standard A\* (311,892 versus 116,563), yet it considered **96.1% fewer candidate transitions** (922,167 versus 23,720,847). Standard A\* tests many possible departure charge levels against outgoing roads. The incremental version can add a single charge step or take a feasible road. That difference explains how more state expansions can still mean less work. [Recorded search counts and plans](experiments/battery-sensitivity-original.json)

### Roads and charging stations in two regions

We selected 12 directed trips across two networks. The southwestern network linked Daejeon, Jeonju, Gwangju-Songjeong, and Mokpo stations with 11 charging sites. The east coast network linked Busan, Pohang, Donghae, and Gangneung stations with 10 charging sites. We enforced driving directions and turn restrictions, searched with four weightings of time and distance, and retained routes for which no alternative was at least as good on both measures and better on one.

Across 392 pairs of locations, we found 1,330 road alternatives. Of those pairs, 386 had at least two options. From Busan Station to the Bulguksa Temple parking lot, one route covered 96.59 km in 70 min. Another covered 86.40 km in 74 min 6 s. At 55% starting SoC with a 5% arrival reserve, the modeled range was 89.76 km. Only the second route was within range. [OSM traces for both routes](experiments/busan-bulguksa-road-traces.geojson)

To isolate the effect of road choice, we held power constant, used a one-percentage-point SoC grid, and kept the same wait seeds. All 396 cases had a feasible plan both with time-based roads alone and with shorter-distance alternatives available. Adding those alternatives improved arrival time in 271 cases. The mean saving across all cases was 3 min 40 s and the median was 30 s. On Jeonju Station → Mokpo Station at 45% SoC with seed 4, trip time fell from 3 h 8 min 3 s to 2 h 37 min 33 s. [Paired results by case](experiments/landmark-road-alternatives-comparison.json)

The evidence required for station access also affected coverage. Of 476 stations automatically linked to roads nationwide, 463 had a KEPCO public-use code. All 396 regional cases remained feasible with that filter. Requiring both a public-use code and either a nearby access road or a matching charging point left 341 feasible cases. Requiring a public-use code and an explicit OSM charging-point match left 11. We checked sites awaiting review against 46,929 OSM parking areas, but none met all the stricter criteria for inclusion. These counts cannot establish closure rates or actual public access. [Access evidence and counts by filter](experiments/station-access-audit.json)

### Search performance in the two independent regions

We tested 12 directed trips at starting SoCs of 13%, 25%, and 45% under 11 wait conditions, giving 396 base cases. We ran six configurations per case, covering the baseline, reserve only, taper only, both reserve and taper, a 0.5-percentage-point grid, and a lower-power charger assumption. Dijkstra, standard A\*, and incremental charging A\* agreed on arrival time and charging stop count in all **2,376 runs**. Agreement on those two metrics still allows different stations or charging amounts. We independently checked the time totals, SoC at each step, queue waits, and energy added in the returned plans.

All 396 base cases reached the destination. With a 5% intermediate reserve and taper, 277 plans included multiple stops. Of those, 99 started at 13% SoC, 88 at 25%, and 90 at 45%. Refining the SoC grid from 1 to 0.5 percentage points under the same reserve and taper settings changed arrival time in 272 of 396 cases. The largest absolute difference was about 77 s.

| 5% intermediate reserve, taper, one-point grid, recorded charger ratings | Cases | Standard A\* median | Incremental charging A\* median |
| --- | ---: | ---: | ---: |
| Both new regions | 396 | 67.65 ms | 5.21 ms |
| Multi-stop cases in both regions | 277 | 112.86 ms | 6.97 ms |
| Multi-stop cases in the southwest | 79 | 81.89 ms | 5.62 ms |
| Multi-stop cases on the east coast | 198 | 122.08 ms | 7.35 ms |

Both implementations use Python's `NamedTuple` for state keys. The incremental key also records whether charging has started on this visit. We warmed up each case on the same machine and alternated the execution order over six timed runs. Each table entry is the median of the per-case medians. The incremental method was faster in 393/396 cases overall and 277/277 multi-stop cases.

Timing began at search initialization on a prepared candidate graph and ended after route reconstruction. We compared against the baseline implementation that enumerates many charge levels at once. The measurements exclude OSM extraction, map rendering, and HTTP communication. We did not benchmark commercial navigation systems. [Benchmark and independent route checks](run_battery_sensitivity.py) · [Per-case timings and returned plans](experiments/battery-sensitivity-landmarks.json)

On **Jeonju Station → Mokpo Station**, starting at 25% SoC with seed 4, all three exact searches selected the Hanok Village public parking lot. The vehicle arrived there at 22%, waited 27 min, added 24.992 kWh, and left at 93%. Total trip time was **3 h 11 min 6 s**. Greedy selected the same station but charged to 99% and took **3 h 50 min 58 s**. The interface lets you vary the trip, starting SoC, wait scenario, and charging curve. [Run the Jeonju–Mokpo example locally](http://127.0.0.1:8765/landmarks.html)

### Refining the battery grid to 0.1 percentage points

We reran all 396 cases from the two regions with incremental charging A\*. We kept each trip’s starting SoC, road alternatives, charger power, wait seed, 5% reserve at both charging stops and the destination, and high-SoC taper unchanged. At both 1 and 0.5 percentage points, arrival times and stop counts matched the previous records for all 396 cases. Every trip finished at all three resolutions. We recomputed the time, energy added, and SoC for each returned plan.

| Grid change in percentage points | Shorter / unchanged / longer trip | Mean saving across 396 cases | Largest saving |
| --- | ---: | ---: | ---: |
| 1 → 0.5 | 272 / 124 / 0 | 22.37 s | 76.72 s |
| 0.5 → 0.1 | 396 / 0 / 0 | 22.60 s | 57.73 s |
| 1 → 0.1 | 396 / 0 / 0 | 44.97 s | 102.99 s |

On Jeonju Station → Mokpo Station (25%, seed 4), all three grids selected the Hanok Village public parking lot. With either the 1-point or the 0.5-point grid, the vehicle arrived at 22% and charged to 93%. With the 0.1-point grid, it arrived at 22.1% and charged to 92.9%. Modeled trip time fell by about 12 s, from 3 h 11 min 5.82 s to 3 h 10 min 53.95 s. A finer grid offers more precise charging choices and reduces the effect of rounding up energy use on each road leg.

For grid steps of 1, 0.5, and 0.1 percentage points, median search times were **7.12 ms, 12.28 ms, and 63.62 ms**, respectively. We warmed up each case and grid once on the same machine, then rotated the order across three timed runs per grid. We took the median for each case and then the median across the 396 cases. Timing covered the search on the prepared graph through route reconstruction. We used only incremental charging A\* at 0.1 percentage points. This experiment did not test agreement with other algorithms at that resolution or measure error against real arrival times. [Per-case results and timings](experiments/landmark-tenth-grid-comparison.json) · [Reproduction script](run_tenth_grid_benchmark.py)

### Following two queue policies all the way to the destination

The National Museum of Korea (KEPCO station 3084) illustrates the difference between the queue models. With seed 4, we recorded the wait at minutes 0, 2, 4, 6, 8, 10, and 12.

- **Independent redraws** produced waits of 0, 26, 8, 0, 8, 0, and 23 min.
- **A persistent queue** produced waits of 0, 0, 5, 3, 8, 6, and 8 min. Every two minutes the queue cleared up to two minutes of existing work. New work lasting 3–12 min arrived with a probability of 25% per update.

Both models used simulated assumptions without calibration against observed queues.

We compared one-stop plans on Seoul Station → Gocheok Sky Dome (9%), Busan Station → Haeundae Station (10%), and Daejeon Station → Cheongju International Airport (13%). One vehicle kept its original plan and the other replanned. The simulated wait was the same for both vehicles at a given seed, station, and time. Neither policy could see future waits. Each vehicle incurred the wait in effect when it arrived at the station. Both vehicles finished in all 60 pairs across 3 trips, 10 seeds, and 2 queue models.

| Queue model | Replanning faster | Tied to the nearest second | Replanning slower | Mean saving across all pairs |
| --- | ---: | ---: | ---: | ---: |
| Independent redraw every 2 min | 7 | 20 | 3 | 67 s |
| Persistent queue | 4 | 25 | 1 | 58 s |

On Seoul Station → Gocheok Sky Dome with the persistent queue and seed 2, keeping the original stop at the National Museum of Modern and Contemporary Art, Seoul (MMCA Seoul) took 30 min 22 s and cost KRW 721. Switching once to the Seoul Western District Prosecutors’ Office took 26 min 7 s and cost KRW 518.

On Daejeon Station → Cheongju International Airport with independent redraws and seed 2, the vehicle switched stations five times and ended up back at its first choice. It arrived 11 min 54 s later and spent about KRW 653 more. Both examples compare completed simulated trips. The cost estimates use the model’s member rates. [Completed trips and switching history](experiments/queue-policy-finish.json)

### Retesting the switching rule from slide 6

The **6 min 50 s** shown in the Daejeon demo was the predicted saving from switching from Namseon Park to Daejeon City Hall. The five-switch trip to Cheongju Airport had a different first decision. Four minutes after departure, the vehicle switched from Namseon Park to KEPCO’s Daejeon–Chungnam branch for a predicted saving of **39.20 s**. The first switch on Seoul Station → Gocheok Sky Dome under the persistent queue with seed 2 had a predicted saving of **183.10 s**.

We replayed both trips to completion with the same inputs and simulated queues, varying only the rule for switching stations. The table gives the number of station changes and the final arrival difference relative to keeping the original station, rounded to the nearest second. Route changes to the same station did not count as switches. We excluded the policy that prioritizes a battery reserve and a reachable backup station from this comparison.

| Rule for changing stations | Daejeon Station → Cheongju Airport (independent, seed 2) | Seoul Station → Gocheok Sky Dome (persistent, seed 2) |
| --- | --- | --- |
| Any predicted saving | 5 switches, 11 min 54 s later | 1 switch, 4 min 15 s earlier |
| At least 3 min saved | 0 switches, tied | 1 switch, 4 min 15 s earlier |
| At most 1 switch, no minimum saving | 1 switch, 19 min 8 s later | 1 switch, 4 min 15 s earlier |
| At least 3 min saved and at most 1 switch | 0 switches, tied | 1 switch, 4 min 15 s earlier |
| At least 5 min saved | 0 switches, tied | 0 switches, tied to the nearest second |

In Daejeon, the one-switch policy used its only opportunity for a predicted saving of 39 s. The car then waited 20 min at the new station. In Seoul, a five-minute threshold blocked a useful switch. Two examples are insufficient to choose a threshold for all trips. [Daejeon replay](experiments/queue-switch-controls-daejeon-airport.json) · [Seoul replay](experiments/queue-switch-controls-seoul-gocheok.json) · [Experiment code](run_switch_control_cases.mjs)

### When a queue forms just before arrival

**Can the vehicle still reach another station, and will switching get it to the destination earlier?** We added a reserve-aware policy that checks both conditions. A backup is feasible if a road route lets the Ray EV reach another station with at least 5% SoC. Before joining the queue, the planner compares the remaining time to the destination if the driver stays against the time required to drive to the backup, charge there, and finish the trip. It allows one such detour if the reserve holds and the predicted saving is at least three minutes.

On Seoul Station → Gocheok Sky Dome, we held the original route to MMCA Seoul fixed and varied the simulated queue at arrival. This isolated the last decision after the vehicle had already committed to a station. The next experiment allowed changes from departure. The verified road route from MMCA Seoul to the Korea Federation of Banks covered 2.499 km. Including the links between each site and the road, the car needed **at least 6.4032% SoC** at the museum to reach the second site with 5% remaining.

| SoC at MMCA Seoul | Museum wait | Backup wait | Decision before joining the queue | Simulated arrival relative to waiting at the museum |
| ---: | ---: | ---: | --- | ---: |
| 6.0443% | 25 min | 0 min | Stay at the museum. No backup met the reserve. | Tied |
| 7.0443% | 25 min | 0 min | Charge at the Korea Federation of Banks. | 21 min 39 s earlier |
| 7.0443% | 25 min | 25 min | Stay at the museum. The saving was too small. | Tied |

Both SoC levels kept the museum in the zero-wait control. We used actual OSM roads and KEPCO sites but set the waits to isolate each scenario. The first station’s arrival SoC refers to the mapped road connection. We did not measure it inside the parking lot or verify internal access, site opening status, or energy used by climate control while waiting. [Six controlled runs](experiments/queue-arrival-shock.json) · [Experiment procedure](run_arrival_queue_shock.mjs)

We then ran three policies to completion under the same 60 conditions across the Seoul, Busan, and Daejeon trips, ten seeds, and two queue models. For the original two policies, we checked the station, switch count, and total time against the archived results. A reachable backup means that when the car arrived at the station where it finally charged, its **remaining energy before charging** would have let it reach a different public station with 5% left. This measures the availability of an option, regardless of whether the car took it.

| Outcome over 60 simulated trips | Original plan | Time-first replanning | Reserve-aware replanning |
| --- | ---: | ---: | ---: |
| Reachable backup at the final charging station | 44 | 37 | 58 |
| Below 5% SoC at the final charging station | 0 | 1 | 0 |
| Total station changes en route or just before queuing | 0 | 26 | 13 |

Reserve-aware replanning arrived **3 min 17 s later on average** than time-first replanning. Rounding the differences to the nearest second gave 4 faster trips, 35 ties, and 21 slower trips. The largest delay was 27 min 43 s and the largest saving was 11 min 54 s. In two cases the car actually left the target station for a backup before joining the queue. Preserving a fallback option can cost travel time. We fixed the reserve at 5% and the switching threshold at three minutes without optimizing either value. [Decisions, waits, and arrivals for all 60 cases](experiments/queue-policy-guarded.json) · [Benchmark](run_guarded_queue_benchmark.mjs)

### How often the nearest station wins depends on which cases count

In the two new regions, we compared one-stop plans for the Ray EV using a 5% intermediate reserve and charging taper. We combined the road options from origin to station and from station to destination. Both policies used the fastest available plan through each individual station.

Of the 360 cases across ten wait seeds, 230 had no feasible plan within the one-stop limit. The nearest station matched the fastest trip time in 79 of the 130 feasible cases (60.8%). Among the 70 cases with **at least two feasible stations**, the nearest matched the fastest in only **19 (27.1%)**. Those 70 cases covered seven trip and starting-SoC combinations, each repeated with ten seeds. [Case counts and station choices](experiments/landmark-nearest-comparison.json)

We also reran Seoul City Hall → Gimpo Airport Station with the original 60 kWh vehicle at 8% SoC and seed 2. The nearer Korea Federation of Banks site was 1.371 km away, with a 24 min wait and a total trip time of 50 min 37 s. MMCA Seoul was 1.539 km away, with no wait and a total of 25 min 9 s. Both the default and expanded search budgets returned these choices, with three and five station candidates respectively. [Default budget](experiments/landmark-gimpo-nearest.json) · [Expanded budget](experiments/landmark-gimpo-nearest-expanded.json)

Earlier work introduced the idea of representing battery levels in layers. Our contribution was to implement two representations of charging states on Korean candidate road networks, compare them under the same objective, and reconstruct and verify both the road sequence and the energy added at each stop. [Baum et al. on routing with charging stops](https://doi.org/10.1287/trsc.2018.0889) · [Bruni et al. on SoC layers and nonlinear charging](https://doi.org/10.1002/net.22251)

## Research question

**Which roads, charging stations, and amounts of energy minimize travel time while respecting the battery constraints?** Total trip time includes driving, charging, and waiting to charge. Battery energy must stay nonnegative on the road, with at least 5% SoC remaining at the destination. The multi-stop experiments place no upper limit on the number of charging stops.

We ran Dijkstra, standard A\*, and Greedy Best-First on the same driving and charging states and compared completion rates, trip times, and expanded states. The initial single-stop experiment compared choosing the station with the shortest first road leg against choosing the fastest complete plan from the same candidates.

## Data and road network

| Source | Experimental input | Use |
| --- | --- | --- |
| OpenStreetMap roads in South Korea | Geofabrik `south-korea-261128.osm.pbf`, snapshot at 06:20 KST on November 29, 2026 | Distance, speed, travel direction, and turn restrictions |
| KEPCO station coordinates | Archived `kepco-stations-20251231.csv` | Station ID, address, latitude, and longitude |
| KEPCO charger capacity | Archived `kepco-charger-capacity-20240603.csv` | Station ID, charger ID, and rated power |
| KEPCO charger codes | Archived `kepco-charger-codes-20230531.csv` | Usage categories and access review |

Nodes represent intersections and points along road geometry. Directed edges represent legal driving directions. We estimated each edge’s driving time from its length and the recorded speed limit, using a default by road type when needed. The graph contains **9,523,275 nodes and 18,826,175 directed edges**. Routing respects vehicle direction and basic turn restrictions at single junctions. [Geofabrik South Korea extract](https://download.geofabrik.de/asia/south-korea/) · [OpenStreetMap attribution and license](https://www.openstreetmap.org/copyright) · [Project data setup](README.md#data-setup)

We joined KEPCO coordinates and power ratings by station ID, yielding **10,123 chargers at 4,492 sites**. The routing graph uses the **762 chargers at 476 sites** that we could link automatically to roads. We included usage codes in the access review only when both the station and charger IDs matched. For each linked site, we saved the road segment and the allowed entry and exit directions. Four sites matched an explicit OSM charging point. For the other 472, we inferred access from OSM road geometry and directed paths. [KEPCO coordinates](https://www.data.go.kr/data/15102458/fileData.do) · [Charger capacity](https://www.data.go.kr/data/15039557/fileData.do) · [Charger codes](https://www.data.go.kr/data/15114166/fileData.do) · [Nationwide matching results](README.md#snapshot)

## Multi-stop route optimization

### Search states and route cost

We modeled the Kia Ray EV with a 35.2 kWh battery and its rated combined efficiency of 5.1 km/kWh. Kia’s published 10–80% fast-charging time implies an average power of about 37 kW. The baseline model uses the lower of 37 kW and the charger’s rated power. [Kia Ray EV specifications](https://www.kia.com/kr/vehicles/ray-ev/specification) · [Kia Ray EV owner’s manual](https://ownersmanual.kia.com/full_pdf/TAMEV/2027/ko_KR)

The baseline search tracks the current location and SoC in whole percentage points. It rounds each road leg’s energy use up to a whole number of grid steps. At a station, the search considers departure levels from the current SoC through 100% and the roads reachable at each level. The visit incurs a wait and charging time only if the vehicle adds energy. We compare the sum of driving, charging, and waiting across plans that meet the destination reserve. [Multi-stop optimizer](multi_stop_optimizer.py)

| Algorithm | Search priority |
| --- | --- |
| Dijkstra | Elapsed time `g` |
| Standard A\* | Elapsed time plus a lower bound on remaining time, `g + h` |
| Greedy Best-First | Lower bound on remaining time, `h` |

A\* and Greedy share the same lower bound. The first component is the shortest possible driving time to the destination with battery constraints relaxed. The second is the time needed to charge any energy shortfall at the model’s highest power, given the minimum remaining energy use and the destination reserve. Reverse searches from the destination supply the driving-time and energy bounds. The heuristic assumes zero wait. [Heuristic and search implementation](multi_stop_optimizer.py)

Incremental charging A\* keeps the same `g + h` priority. It tracks whether charging has already begun at the current station. Adding the first increment incurs the queue wait and counts as one stop. Adding the next increment during that visit incurs only the extra charging time. Two states at the same location and SoC can therefore have different future costs. Keeping them separate preserves the option to continue a session whose wait has already been paid.

### Experimental design

For the 12 original urban, intercity, and highway-corridor trips, we used starting SoCs of 8%, 13%, 25%, and 45%. We also tested 110 directed trips among 11 cities at 13% SoC. Two origin–destination pairs appeared in both networks with different candidate graphs. This gave us 120 distinct directed trips and 158 combinations of trip, starting SoC, and graph. With zero wait and seeds 1–10, we compared the three algorithms in 1,738 scenarios. [Original trip graphs](experiments/multistop-existing-networks.json) · [Regional graph](experiments/multistop-regional-network.json)

All three algorithms used the same directed road legs, stations, battery model, and waits within each scenario. Trip time measures simulated elapsed time to the destination. The expansion count includes states expanded before removing the goal state from the queue. It excludes reverse preprocessing for the heuristic.

### Multi-stop results

The first experiment used total trip time as the objective.

| Algorithm | Trips completed | Minimum time on the candidate graph | Mean states expanded | Mean delay from minimum |
| --- | ---: | ---: | ---: | ---: |
| Dijkstra | 1,738/1,738 | 1,738/1,738 (100%) | 391.93 | 0 s |
| Standard A\* | 1,738/1,738 | 1,738/1,738 (100%) | 60.29 | 0 s |
| Greedy Best-First | 1,738/1,738 | 1,063/1,738 (61.2%) | 2.60 | 4 min 57 s |

A\* expanded fewer states than Dijkstra in 1,723 cases and tied in 15. The 84.6% reduction comes from the total expansion counts of 681,168 for Dijkstra and 104,776 for A\*. Greedy’s mean delay was 74.50 s with zero wait and 319.63 s with simulated waits. Both means include ties. [Full results and wait-specific statistics](experiments/multistop-algorithm-comparison.json)

The largest gap occurred on **Seoul City Hall → Daegu City Hall** at 13% SoC with seed 7. Greedy saved **6 min 27 s** in combined driving and charging time compared with Dijkstra. Its simulated waits added up to **58 min**, while Dijkstra’s route had no wait. Greedy arrived **51 min 33 s later**. The time spent in queues outweighed the savings on the road and at the charger. [Raw results for the largest delay](experiments/multistop-algorithm-comparison.json)

### Breaking ties in favor of fewer charging stops

We updated Dijkstra and standard A\* to minimize the sum of driving, waiting, and charging time first. When two totals are exactly equal, they prefer fewer charging stops. Only visits with positive energy added count. Both searches convert all time components into a common integer unit for cost comparisons. Displayed times are rounded to two decimal places. [Multi-stop optimizer](multi_stop_optimizer.py)

We reran all 1,738 scenarios. The two algorithms now agreed on the station sequence and the energy added at every stop in every case. Each algorithm preserved the minimum time recorded in the original experiment. [Original results](experiments/multistop-algorithm-comparison.json) · [Tie-break results](experiments/multistop-stop-tiebreak-comparison.json)

| Cases in which the two algorithms agreed | Before | After |
| --- | ---: | ---: |
| Minimum trip time | 1,738 | 1,738 |
| Sequence of road legs | 1,738 | 1,738 |
| Number of charging stops | 1,733 | 1,738 |
| Station sequence | 1,733 | 1,738 |
| Station sequence and energy added at each stop | 1,517 | 1,738 |

The tie-break reduced the number of stops in 89 Dijkstra cases and 84 A\* cases. On Daegu City Hall → Wonju City Hall at 13% SoC with seed 5, the original searches used three and two stops, respectively. Both now added 25.696 kWh at the Duryu Park tennis courts and 32.736 kWh at the Namseon Park public parking lot. Total time was 5 h 8 min 24.11 s. Multiple routes or charging plans can still have identical times and stop counts. The agreement here applies to these graphs and scenarios. [Raw tie-break comparisons](experiments/multistop-stop-tiebreak-comparison.json)

### Trip time and estimated charging cost

Across the 158 original combinations of trip, SoC, and graph, we treated 107 chargers at 59 stations as individual options. We multiplied energy added by KEPCO’s published member rate for each charger’s rated power band. The KEPCO entry in the rate table was last updated on September 10, 2026. Charging time still used the vehicle’s effective power limit. We assumed that the vehicle was compatible with the listed chargers. Estimated costs cover energy purchased during the trip.

The control assigned zero wait. With seeds 1–10, the station and charger IDs determined a wait of either zero or 3–30 min. Every policy used the same per-charger waits for a given seed. [Official charging rates](https://ev.or.kr/nportal/evcarInfo/initEvcarChargePriceV2.do) · [Rate and wait implementation](charging_price_data.py)

The fastest policy ranks plans by total time, then charging stops, then cost. The lowest-cost policy ranks them by cost, then time, then stops. The five-minute compromise applies the lowest-cost rule to plans within 300 s of the fastest one. To respect the time limit, the search retains both faster, more expensive plans and slower, cheaper plans that reach the same place at the same SoC. [Time and cost optimizer](charging_tradeoff_optimizer.py)

All three policies found a route that met the destination reserve in all 1,738 scenarios. Differences below are relative to each scenario’s fastest plan. Means include cases with no change. [Raw time and cost comparisons](experiments/multistop-time-price-comparison.json)

| Policy | Lower cost | Different sequence of road legs | Mean saving | Mean extra time |
| --- | ---: | ---: | ---: | ---: |
| Lowest cost | 843/1,738 (48.5%) | 664 | KRW 376 | 54 min 44 s |
| Lowest cost within five minutes | 333/1,738 (19.2%) | 309 | KRW 106 | 22 s |

In the 333 cases where the five-minute compromise saved money, the median saving was KRW 391 and the median extra time was 1 min 33 s. The policy changed the station sequence in 296 cases and the number of stops in 56. Across the ten wait seeds, the fastest policy selected different station sequences for 97 of the 158 combinations of trip, SoC, and graph. [Seed-level results and summary](experiments/multistop-time-price-comparison.json)

On Seoul City Hall → Busan City Hall at 13% SoC with seed 3, the fastest plan made three stops and cost KRW 29,337.51. The five-minute compromise followed another route, made four stops, and cost KRW 27,479.37. In the model, another 2 min 46 s saved about KRW 1,858. [Energy added and rates by scenario](experiments/multistop-time-price-comparison.json)

## Single-stop routing implementation

The engine connects the origin and destination to roads open to cars. If it finds a direct route within the battery budget, it returns that route. Otherwise, it selects up to 12 candidate stations based on straight-line distance from the origin, estimated detour toward the destination, and rated power. It searches **origin → station** and **station → destination** separately for each candidate, keeping combinations with legal entry and exit directions. [Road routing and candidate generation](route_engine.py)

The original single-stop model uses **0.18 kWh/km** and reserves **5%** of battery capacity at the destination. Let `Eₐ` be the energy remaining at the station in kWh, `d₂` the remaining road distance in km, and `B` the battery capacity in kWh. The required charge in kWh is `Q = max(0, 0.18 × d₂ + 0.05 × B − Eₐ)`. Effective power is the lower of the station’s highest rated charger power and the vehicle’s 150 kW limit. Dividing the required charge by effective power gives charging time in hours. The engine allows at most one charging stop. [Vehicle and charging model](README.md#map)

### Road search and policy comparison

The regular road search uses A\* with accumulated cost and a straight-line heuristic. The original search could exhaust its budget on a direct trip or the leg after charging. If the search hits that limit without finding a route, a fallback search doubles the weight on the remaining cost estimate. It stops at the first feasible path that respects the battery and road constraints. [Regular and fallback road search](route_engine.py)

The **nearest-station policy** selects the feasible plan with the shortest road distance to the first stop. It breaks ties by total driving time. The **minimum-time policy** selects the plan with the lowest sum of driving, waiting, and charging time from the same candidates. [Policy implementation](route_engine.py)

The prototype map also compares Dijkstra, standard A\*, and Greedy Best-First on the shared candidate graph. Dijkstra uses elapsed time `g`, standard A\* uses `g + h`, and Greedy Best-First uses only `h`, a lower bound on remaining time based on straight-line distance. The displayed expansion counts and runtimes cover the candidate search after the shared OSM road legs have been prepared. The map shows the route, charging station, energy added, arrival SoC, and time breakdown. A batch run over ten seeds shows each algorithm’s trip time by seed and summary statistics. [Prototype and algorithm comparison](README.md#algorithms)

## Single-stop experiment design

We modeled a 60 kWh vehicle with starting SoCs of **8%, 13%, 25%, and 45%**. Four trips in each of three categories gave **48 combinations of trip and starting SoC**. The highway category describes how we selected the trips. Routing could use any eligible road between the endpoints. [Trip coordinates and experiment script](run_strategy_experiment.py)

| Category | Selected trips |
| --- | --- |
| Urban | Seoul City Hall → Gimpo Airport Station, Busan City Hall → Dadaepo Beach Station, Daegu City Hall → Seolhwa-Myeonggok Station, Gwangju-Songjeong Station → Culture Complex Station |
| Intercity | Daejeon City Hall → Cheongju City Hall, Chuncheon City Hall → Hongcheon County Office, Jeonju City Hall → Gimje City Library, Gyeongju Intercity Bus Terminal → Pohang Station |
| Highway corridors | Wonju City Hall → Gangneung City Hall, Jinju Station → Suncheon Station, Jeonju Station → Gwangju-Songjeong Station, Gimcheongumi Station → Gyeongju Station |

We generated the candidate road routes once per trip and starting SoC. The control assigned zero wait to every station. For simulated waits, we hashed each seed from 1 to 10 with the station ID. Roughly 40% of the hash range gave zero wait and the remainder gave 3–30 min. Both policies shared the same station waits for a given seed. The minimum-time policy knew these values before selecting a route. [Wait generation and policy comparison](route_engine.py) · [Batch runs and metrics](run_strategy_experiment.py)

The default search budget allowed **115,000 states per leg** and **620,000 per trip**. We repeated the 16 highway cases with an expanded budget of **400,000 per leg** and **1,600,000 per trip**. Search failure rates use all trip and SoC combinations in the relevant group. We calculated the nearest station’s match rate and mean delay only for successful trips involving a charging stop. A match means the two policies had identical trip times at the stored precision of 0.01 s. Delay is the nearest plan’s time minus the minimum time. Its mean includes ties. [Search limits and aggregation](run_strategy_experiment.py)

## Single-stop results

### Search failure rates

| Scope | Original implementation | After improving direct search | After improving direct and charging-stop search |
| --- | ---: | ---: | ---: |
| All trips, default budget | 16/48 (33.3%) | 12/48 (25.0%) | 0/48 (0%) |
| Highway corridors, default budget | 16/16 (100%) | 12/16 (75.0%) | 0/16 (0%) |
| Highway corridors, expanded budget | 4/16 (25.0%) | 3/16 (18.75%) | 0/16 (0%) |

Improving direct search recovered all four highway trips at 45% SoC under the default budget. Extending the fix to charging stops recovered the 12 remaining cases at 8%, 13%, and 25%. Under the expanded budget, this also recovered the three remaining SoC settings for Gimcheongumi Station → Gyeongju Station. The original search had exhausted the 1.6 million states for that trip while testing two exit directions at the first station. The fallback found a feasible route using the same candidate list. A failure here means **the search returned no route within its budget**.

[Original default run](experiments/charging-strategies.json) · [Default after direct fix](experiments/charging-strategies-after.json) · [Final default run](experiments/charging-strategies-with-exit-recovery.json) · [Original expanded run](experiments/highway-expanded-search.json) · [Expanded after direct fix](experiments/highway-expanded-search-after.json) · [Final expanded run](experiments/highway-expanded-search-with-exit-recovery.json)

### Delay from choosing the nearest station

With the final default budget, 25 of 48 plans went directly to the destination and 23 included a charging stop. Under both budgets, 4 of the 16 highway plans went directly and 12 included charging.

| Final experiment | Zero wait, match rate | Zero wait, mean delay | Ten seeds, match rate | Ten seeds, mean delay |
| --- | ---: | ---: | ---: | ---: |
| All trips, default budget | 4/23 (17.4%) | 2 min 53 s | 31/230 (13.5%) | 9 min 44 s |
| Highway corridors, default budget | 3/12 (25.0%) | 3 min 40 s | 14/120 (11.7%) | 12 min 23 s |
| Highway corridors, expanded budget | 3/12 (25.0%) | 2 min 56 s | 18/120 (15.0%) | 11 min 52 s |

Even with zero wait, the nearest station could add time to the trip. On Gimcheongumi Station → Gyeongju Station at 8% SoC with the expanded budget, the Yanggeum-dong Community Service Center was **7.64 km** away and the Buksam-eup Office was **17.78 km** away. The full routes through those stations covered **129.40 km** and **118.25 km**, respectively. With no wait at either station, the route through the more distant Buksam-eup Office was **10 min 15 s faster**. [Detailed Gimcheongumi–Gyeongju results](experiments/h4-charging-retest-final.json)

Across the default-budget cases with simulated waits, the mean delay was **9 min 44 s** and the median was **7 min 20 s**. With zero wait, the mean was **2 min 53 s** and the median was **1 min 28 s**. The difference reflects both the waits themselves and the route choices they induced. By definition, the minimum-time policy can always match or beat the nearest plan on the same candidate set. The useful questions are **how often the two policies tie and how much time the nearest policy loses when they differ**. [Default-budget results and statistics](experiments/charging-strategies-with-exit-recovery.json)

We matched trips that already had a feasible charging stop before the second fix by trip, SoC, and seed. The station, energy added, and total trip time stayed the same in all 11 previously feasible default-budget cases and all 9 expanded-budget cases. The expanded-budget mean delay with zero wait rose from **30 s to 2 min 56 s** because three newly recovered Gimcheongumi Station → Gyeongju Station cases had large differences between the policies. [Expanded results after the direct fix](experiments/highway-expanded-search-after.json) · [Final expanded results](experiments/highway-expanded-search-with-exit-recovery.json)

## Comparison with Baum et al.

Baum et al. proposed **CHArge** for finding minimum-time EV routes subject to battery constraints. Their model supports multiple charging stops, power that varies with SoC, and battery swaps. They preprocessed the road network and propagated relationships between elapsed time and charge through the search. Their experiments on German and European networks compared exact and heuristic methods using query time, the share of destinations reached, and the increase in travel time over the optimum. [Published paper](https://pubsonline.informs.org/doi/10.1287/trsc.2018.0889) · [CHArge in the authors’ manuscript](https://arxiv.org/pdf/1910.09812#page=27) · [Experimental results in Table 5](https://arxiv.org/pdf/1910.09812#page=35)

| Dimension | Baum et al. | This project’s initial comparison |
| --- | --- | --- |
| Research question | How quickly and accurately can large networks yield minimum-time routes under battery constraints? | How does search strategy affect trip time and search effort when choosing roads, stations, and charging amounts together in Korea? |
| Charging model | Multiple stops, battery swaps, and piecewise-linear functions approximating how charging varies with SoC | Multiple stops, one-percentage-point SoC grid, fixed energy use per kilometer, and linear charging time based on effective power |
| Waiting | Fixed overhead for parking and setup. Occupancy delays and reservations left for future work. | Zero wait and simulated station-specific waits on the same candidate set |
| Data and scope | Main tests on German and European PTV roads with ChargeMap locations, plus an OSM comparison in southern Germany | Road legs from Korean OSM data and KEPCO station candidates for 120 distinct directed trips |
| Optimality and timing | Heuristic solution quality and query time against an exact solution under the paper’s model | Trip time and states expanded for A\* and Greedy, using Dijkstra’s minimum time on the candidate graph as the reference |

Our implementation minimizes arrival time by choosing a station sequence and charging amounts on a graph built from Korean OSM and KEPCO data. We varied search priority while holding simulated waits and charging constraints constant. The studies use different charging models, candidate sets, and evaluation metrics, so their performance figures apply within their respective models and datasets. [Charging model and experimental inputs](https://arxiv.org/pdf/1910.09812#page=7) · [Test data and charging curves](https://arxiv.org/pdf/1910.09812#page=32) · [Future work on occupancy and waiting](https://arxiv.org/pdf/1910.09812#page=38)

## Limitations of the initial experiments

These limits describe the initial design. The follow-up tests above separately examine battery models, shorter road options, evidence for station access, and queue changes through the end of a trip.

1. **Sample coverage.** The 1,738 multi-stop scenarios repeat 158 combinations of trip, starting SoC, and candidate graph under 11 wait conditions. Regional trips all started at 13% SoC. The observed time differences and search effort apply to the selected trips and candidates.
2. **Station coverage and access.** Routing uses 476 automatically linked KEPCO sites. Coordinates and power ratings come from different dates. Most entry and exit links are estimates based on OSM geometry and directed paths. Including other operators could change the candidates and results.
3. **Simplified driving and charging.** Driving times come from static speed data and road classes. Energy use per kilometer stays constant regardless of elevation, speed, or temperature. The initial model assumes constant charging power throughout a session. Rounding energy use up on each multi-stop leg can overstate consumption relative to a continuous model.
4. **Simulated waits.** For each seed in the initial station-level comparison, a station’s wait stays fixed regardless of arrival time or charger count. The minimum-time policy knows those waits in advance, so the results measure sensitivity to supplied waits. Assessing real queue frequency and arrival-time prediction errors requires observations.
5. **Search coverage and optimality.** The multi-stop minimum applies to the selected directed road legs and the one-percentage-point SoC grid. The original single-stop engine limits the search to 12 candidates and fixed state budgets. Fallback road search stops at the first feasible route, further limiting the available OSM alternatives. The time-based road search retains the lowest elapsed time for each node and incoming edge. It can miss a slower but shorter path that would satisfy the battery constraint.

## Conclusion

Tracking both location and battery level lets the planner choose roads, charging stops, and energy at each stop together. On these candidate graphs, standard A\* used a lower bound on remaining time to match Dijkstra’s trip times with fewer state expansions. Greedy expanded very few states and found a feasible route in every initial multi-stop scenario, but accumulated waits sometimes made its trips much longer. In the single-stop experiment, ranking stations by distance from the origin also produced a different order from ranking them by arrival time. Across both experiments, the most useful comparison for a driver trying to arrive early was **the sum of driving, charging, and waiting time for the entire trip**.

## References and reproduction

Baum, M., Dibbelt, J., Gemsa, A., Wagner, D., & Zündorf, T. (2019). Shortest Feasible Paths with Charging Stops for Battery Electric Vehicles. *Transportation Science*, 53(6), 1627–1655. [DOI 10.1287/trsc.2018.0889](https://pubsonline.informs.org/doi/10.1287/trsc.2018.0889) · [Authors’ manuscript](https://arxiv.org/abs/1910.09812)

The project README describes how to prepare the roads and stations. Run the following PowerShell commands from the repository root to reproduce the multi-stop comparisons and the original single-stop experiments. The highway command decodes the category name used in the source data. [Data and preprocessing](README.md#data-setup) · [Multi-stop comparison script](run_multi_stop_algorithm_comparison.py) · [Single-stop comparison script](run_strategy_experiment.py)

```powershell
python sites/ev-routing/run_multi_stop_algorithm_comparison.py sites/ev-routing/experiments/multistop-existing-networks.json sites/ev-routing/experiments/multistop-regional-network.json --output sites/ev-routing/experiments/multistop-stop-tiebreak-comparison-reproduced.json
python sites/ev-routing/run_charging_tradeoff_comparison.py sites/ev-routing/experiments/multistop-existing-networks.json sites/ev-routing/experiments/multistop-regional-network.json --output sites/ev-routing/experiments/multistop-time-price-comparison-reproduced.json
python sites/ev-routing/run_strategy_experiment.py --output sites/ev-routing/experiments/basic-reproduced.json

$highway = ConvertFrom-Json '"\uace0\uc18d\ub3c4\ub85c"'
python sites/ev-routing/run_strategy_experiment.py --category $highway --road-expansions 400000 --plan-expansions 1600000 --output sites/ev-routing/experiments/highway-reproduced.json
```
