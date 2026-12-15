# Does the nearest charging station get you there fastest?
  
**Fastest EV Routes with Charging Stops** · Korea University · DCSS 309 Algorithms · Group C3

> **[▶ Watch the project presentation](https://drive.google.com/file/d/1cG-guwZ7Bd9nYW6QHAHHmUD7JYx-shY-/view?usp=sharing)** · Google Drive

[Run the demo](#run) · [How Incremental Charging A\* works](#incremental) · [Benchmark results](#results) · [Data and references](#references)

A Kia Ray EV leaves Gwangju Songjeong Station with 25% battery and heads for Daejeon Station. In our simulation, stopping at the nearest charger took **4 h 03 min 32 s**. Driving farther to Jangseong brought the trip down to **2 h 47 min 03 s**. Both plans bought exactly **26.752 kWh**.

![Driving, waiting and charging times from Gwangju Songjeong to Daejeon. Charging in Jangseong saved 1 h 16 min 29 s over charging in Usan-dong.](docs/images/ev-nearest.png)

*Figure 1. One charging stop, queue seed 4 and a 5% reserve on arrival at both the charger and the destination. [Comparison data](sites/ev-routing/experiments/landmark-nearest-comparison.json) · [Road segments used to reconstruct each trip](sites/ev-routing/experiments/multistop-landmark-networks.json)*

The Jangseong route added about 4 min 35 s of driving. It also eliminated a 12-minute queue and cut roughly 69 minutes of charging. The Usan-dong charger delivered 14 kW. At Jangseong, the car could draw up to 37 kW and leave at 88%, avoiding the slowest part of the charging curve above 90%.

That result shaped our design. **The planner chooses the route, charging stops and energy to buy at each stop together.** Our [Incremental Charging A\* solver](#incremental) matched Dijkstra's minimum trip time and stop count in all 2,376 test cases. On 277 multi-stop cases, it cut median search time from 112.86 ms to 6.97 ms compared with standard A\*.

## The problem with choosing the nearest charger

The shortest road distance to the Usan-dong station was 3.8 km. Jangseong was 21.8 km away. How often does driving farther pay off?

We first asked which stations would let the driver finish with one charging stop. We ranked those stations by the shortest road distance from the origin, then found the fastest complete trip through each station. The fastest route can take a slightly longer approach. For example, the quickest plan through Usan-dong drove about 3.9 km to reach it.

We tested 12 directional routes in southwestern South Korea and along the east coast, three initial battery levels (13%, 25% and 45%) and ten queue seeds. The conclusion depends on **which of the 360 cases offered a real choice**.

| Feasible stations with one charging stop | Cases | Nearest station was fastest, including ties |
| --- | ---: | ---: |
| None | 230 | No comparison possible |
| One | 60 | All 60 |
| Two or more | 70 | **19 of 70 (27.1%)** |

Across all 130 feasible cases, the nearest station was optimal in 79 (60.8%). But 60 of those cases had only one option. When drivers had a choice, going to the nearest charger cost **29 min 44 s on average**, including ties. Even with every queue set to zero, the nearest station was slower in four of the seven cases with alternatives.

Those 70 comparisons came from just seven route and battery combinations, each repeated with ten seeds. We cannot generalize 27.1% to drivers nationwide. The 230 unsuccessful cases also raise a second question. Could the car finish if we allowed **multiple charging stops**?

[One-stop experiment](sites/ev-routing/run_landmark_nearest.py) · [Case-level results](sites/ev-routing/experiments/landmark-nearest-comparison.json)

## Building a route planner that tracks battery charge

### What we measured and what we simulated

We first identified drivable roads across South Korea. We then built a smaller candidate graph for each trip, with alternative road segments connecting the origin, charging stations and destination. All four algorithms received the same roads and charging conditions.

| Input | How the planner uses it |
| --- | --- |
| [OpenStreetMap extract for South Korea](https://download.geofabrik.de/asia/south-korea.html) | The November 28, 2026 UTC snapshot yielded 9,523,275 nodes and 18,826,175 directed edges. The graph respects one-way streets and static turn restrictions at individual junctions. |
| Korea Electric Power Corporation (KEPCO) [locations](https://www.data.go.kr/data/15102458/fileData.do), [charger ratings](https://www.data.go.kr/data/15039557/fileData.do) and [usage codes](https://www.data.go.kr/data/15114166/fileData.do) | Joining the public data files by ID matched 10,123 chargers at 4,492 sites to locations and power ratings. The nationwide map uses **762 chargers at 476 sites** where our procedure linked both inbound and outbound roads. |
| [Kia Ray EV specifications, 14-inch wheels](https://www.kia.com/kr/vehicles/ray-ev/specification) | We modeled a 35.2 kWh battery, 5.1 km/kWh efficiency and an estimated vehicle limit of 37 kW. In the tapering model, the limit drops to 25 kW at 80% charge and 15 kW at 90%. The lower of the vehicle limit and charger rating applies. |
| Station queues | Static tests used zero wait or a fixed wait per station from seeds 1 through 10. In the replanning tests, simulated waits at all stations changed every two minutes. |

A separate [road profile experiment](sites/ev-routing/experiments/road-profile-performance.json) combined three routing preferences (fastest, highway preferred and toll-free), 20 initial battery levels from 5% through 100% in five-percentage-point steps, and candidate sets of 3, 6 or 12 stations.

Access remains a source of uncertainty. At 472 of the 476 connected sites, we inferred access from the shape of the approach roads. A marker on the map cannot guarantee that a gate is open or a charger is free. [Data preparation](sites/ev-routing/README.md#data-setup) · [Station access audit](sites/ev-routing/experiments/station-access-audit.json)

### How each algorithm decides what to explore next

A car arriving at a station with 10% charge has fewer options than one arriving with 60%. Each search state therefore tracks both location and state of charge (SoC). The car can take a road segment only if it has enough energy. It must reach the destination with at least 5% remaining.

**Minimize total trip time = driving time + queue time + charging time.** If two plans tie, prefer the one with fewer charging stops. We use `g` for elapsed time and `h` for a lower bound on the time still required.

| Algorithm | Priority | Search behavior |
| --- | --- | --- |
| [Dijkstra][dijkstra] | `g` | Examines the state with the least elapsed time first. It provides the reference optimum on each candidate graph. |
| [Standard A\*][astar] | `g + h` | Adds the lower bound to elapsed time. At a charger, it considers combinations of departure charge levels and outgoing roads. |
| Greedy Best-First | `h` | Explores the state with the smallest estimated time remaining. Ignoring time already spent can lead to a later arrival. |
| **Incremental Charging A\*** | `g + h` | Uses the same priority as standard A\*. It represents charging as a sequence of small steps that can be shared across outgoing roads. |

For the multi-stop search, `h` combines **minimum driving time** with **the time needed to cover any unavoidable energy deficit at the fastest available charging rate**. We work backward from the destination to compute minimum driving time and minimum energy use separately. Even if they come from different roads, each is a lower bound. Ignoring queues and tapering keeps the estimate optimistic. [Heuristic implementation](sites/ev-routing/multi_stop_optimizer.py#L194-L210)

<a name="incremental"></a>

### How Incremental Charging A\* cuts repeated work

Imagine arriving at a charger with 20% battery. With a one-percentage-point grid, our standard implementation tries feasible departure levels for each outgoing road. It may evaluate charging to 21%, 22% and 23% many times across those roads.

Our incremental implementation asks a simpler question at each level. **Should the car leave now or charge one more step?** To reach 22%, the solver extends the state it already computed at 21%. Every outgoing road can reuse that work.

| Current state | Next action | Time added | New stops |
| --- | --- | --- | ---: |
| Arrived at 20%, charging has yet to start | Charge to 21% | Queue plus first charging step | +1 |
| Charging at 21% | Charge to 22% | One charging step | 0 |
| Charging at 22% | Drive to the next location | Road segment travel time | 0 |

The key detail is **whether the driver has already waited**. Suppose two cars have the same charge at the same station. One arrives at minute 10 and faces an eight-minute queue. The other has spent 13 minutes on the trip and is already charging. If both need one more minute of charging, the first can leave at minute 19 and the second at minute 14. Keeping only the earliest arrival would discard the better plan.

We compare elapsed time and stop count only for states with matching `(location, charge level, stops remaining, charging started on this visit)`. Driving resets the charging flag. When reconstructing the route, the solver merges consecutive charging steps into one stop. [State definition](sites/ev-routing/multi_stop_optimizer.py#L89-L100) · [Transitions and updates](sites/ev-routing/multi_stop_optimizer.py#L529-L575) · [Route reconstruction](sites/ev-routing/multi_stop_optimizer.py#L261-L282)

This also explains why the two A\* implementations can return the same optimum. With fixed waits and the same battery grid, a single charge from 20% to 23% can be split into three steps. Their charging times add up, the queue is paid once, and the stop count stays the same. Merging the steps back into one action preserves both objectives.

<a name="results"></a>

## Results

### Same charger, same queue, almost 40 minutes apart

In the [default demo](#run), the car travels **from Jeonju Station to Mokpo Station with 25% charge and queue seed 4**. All four algorithms arrive at the Hanok Village Public Parking Lot with 22% remaining and wait 27 minutes. Their decisions diverge at the charger.

| Trip metric | Dijkstra and both A\* variants | Greedy Best-First |
| --- | ---: | ---: |
| Departure charge / energy added | 93% / 24.992 kWh | 99% / 27.104 kWh |
| Driving distance | 162.683 km | 158.491 km |
| Driving time | 1 h 58 min 19 s | 2 h 29 min 45 s |
| Charging time | 45 min 47 s | 54 min 14 s |
| Battery at destination | 5% | 13% |
| **Total including the queue** | **3 h 11 min 06 s** | **3 h 50 min 58 s** |

Greedy drove 4.192 km less but spent about 31 min 26 s longer on the road. It also charged longer in the slowest band above 90%. Every destination state has `h = 0`, so Greedy can select a slower arrival first. The final gap was **39 min 52 s**. We rounded the totals after adding all segments. [Demo code](sites/ev-routing/landmark_web.py) · [Input graph](sites/ev-routing/experiments/multistop-landmark-networks.json)

An earlier benchmark covered 120 distinct trips. We tested 158 combinations of trip, initial charge and candidate graph under 11 queue conditions. Standard A\* matched Dijkstra's minimum trip time in **all 1,738 cases**. Greedy matched it in **1,063 cases (61.2%)** and took 4 min 57 s longer on average across all cases. [Initial benchmark data](sites/ev-routing/experiments/multistop-algorithm-comparison.json)

### Did the new solver find the same optimum faster?

We built a separate set of candidate graphs for southwestern South Korea and the east coast. **12 directional trips × 3 initial charge levels × 11 queue conditions gave us 396 base cases.** We ran each case under six configurations. They covered the baseline, a 5% reserve at charging stops, charging taper, both constraints together, a half-percentage-point battery grid and access to lower-power chargers only.

**Dijkstra, standard A\* and Incremental Charging A\* agreed on minimum trip time and charging stop count in all 2,376 runs.** The two A\* implementations still returned different stop-by-stop charging records in **1,365 runs**. Several plans can achieve the same objective. [Verification code](sites/ev-routing/run_battery_sensitivity.py) · [Individual plans](sites/ev-routing/experiments/battery-sensitivity-landmarks.json)

![Across 277 multi-stop trips, median search time fell from 112.86 ms to 6.97 ms. Incremental Charging A* generated fewer candidates while expanding more states.](docs/images/ev-search-cost.png)

*Figure 2. Of the 396 cases using a one-percentage-point grid, a 5% reserve at charging stops and tapering, 277 had at least two charging stops in the selected plan. [Timing records](sites/ev-routing/experiments/battery-sensitivity-landmarks.json) · [Chart calculations](docs/plot_ev_results.py)*

The incremental solver expanded **2.39 times as many states** because it also examined intermediate charging levels. Yet it generated **97.4% fewer candidate transitions** in total. Avoiding repeated combinations of roads and departure levels saved more work than the extra states cost.

Incremental Charging A\* was faster in all 277 multi-stop cases. Median search time fell from **112.86 ms to 6.97 ms**, a **16.2×** ratio between the two medians. Across the full set of 396 cases, the incremental solver was faster in 393.

<details>
<summary>How we measured search time</summary>

We warmed up both implementations on Windows 11 with Python 3.14.3, then alternated their execution order over six runs per input. We took the median of six measurements for each case, then the median across cases. Timing started with a prepared candidate graph and ended after reconstructing the route and charging plan. It excludes graph construction, HTTP requests and map rendering. We measured elapsed time in milliseconds. CPU utilization was outside the scope of this benchmark.

[Environment and repeated measurements](sites/ev-routing/experiments/battery-sensitivity-landmarks.json) · [Breakdown by initial charge](sites/ev-routing/experiments/battery-landmark-breakdown.json)

</details>

## Trade-offs

### 1. How much is a finer battery grid worth?

Agreement on a fixed grid leaves open a practical question. Would a finer grid change the arrival time? We reran Incremental Charging A\* on the same 396 cases, changing only the battery step size. The reserve stayed at 5% at charging stops and at the destination.

![For steps of 1, 0.5 and 0.1 percentage points, mean trip time savings relative to the coarsest grid were 0, 22.37 and 44.97 seconds. Median search times were 7.12, 12.28 and 63.62 ms.](docs/images/ev-grid.png)

*Figure 3. Simulated time saved on the road appears on the left. Solver runtime appears on the right. This experiment used three runs per grid size, separate from Figure 2. [All 396 cases](sites/ev-routing/experiments/landmark-tenth-grid-comparison.json) · [Reproduction script](sites/ev-routing/run_tenth_grid_benchmark.py)*

Reducing the step from 1 to 0.5 percentage points shortened 272 trips and left 124 unchanged. At 0.1 percentage points, **all 396 trips** improved again, by **22.60 seconds on average and up to 57.73 seconds**. Finer steps reduce the effect of rounding up energy consumption on each road segment and let the driver charge closer to the required amount. The last refinement increased median search time by about 5.2×.

### 2. How long would you wait to save money?

In a separate experiment, we revisited the 1,738 initial cases with individual charger queues and tariffs. The planner could choose among chargers at the same site. We used published KEPCO member rates to estimate the cost of energy purchased during the trip.

| Selection rule | Cases cheaper than the fastest plan | Mean savings | Mean delay |
| --- | ---: | ---: | ---: |
| Lowest charging cost | 843 | KRW 376 | 54 min 44 s |
| Lowest cost within five minutes of the fastest plan | 333 | KRW 106 | 22 s |

The averages include ties. A driver who sets a maximum acceptable delay can put a clear limit on the time spent saving money. The estimates exclude tolls, energy purchased before departure and differences in actual operator billing. [Tariff snapshot](sites/ev-routing/web/charging-tariff.json) · [Time and cost solver](sites/ev-routing/charging_tradeoff_optimizer.py) · [Results](sites/ev-routing/experiments/multistop-time-price-comparison.json)

### 3. Should the driver switch stations every time the queue changes?

We simulated two vehicles on each of three trips. One kept its initial plan. The other recalculated every two minutes. The routes connected Seoul Station to Gocheok Sky Dome, Busan Station to Haeundae Station, and Daejeon Station to Cheongju International Airport.

For a given model, seed and time, both vehicles saw the same wait at every station, regardless of their route. Neither could see future queues. Each vehicle paid the wait in effect when it arrived.

- **Independent queues** redraw the wait at every station every two minutes.
- **Persistent queues** shrink as time passes. Every two minutes, each station has a 25% chance of receiving another 3 to 12 minutes of demand.

![Across three trips, two queue models and ten seeds, replanning produced 11 earlier arrivals, 45 ties and four later arrivals.](docs/images/ev-queues.png)

*Figure 4. Each cell shows the original plan's completed trip time minus the replanned trip time. Positive values mean that replanning saved time. [Trip outcomes and switching history by seed](sites/ev-routing/experiments/queue-policy-finish.json)*

At one-second precision, replanning finished **earlier in 11 pairs, tied in 45 and finished later in four**. In the Daejeon case with independent queues and seed 2, the first switch promised a 39.2-second gain. Five switches later, the car arrived 11 min 54 s late relative to the original plan. We changed only the switching rule and reran this case alongside a successful switch in Seoul.

| Rule for switching stations | Daejeon → Cheongju Airport, independent, seed 2 | Seoul → Gocheok, persistent, seed 2 |
| --- | ---: | ---: |
| Switch for any predicted gain | 11 min 54 s later | 4 min 15 s earlier |
| Require a predicted gain of at least three minutes | Same as original | 4 min 15 s earlier |
| Allow just one switch, with no minimum gain | 19 min 08 s later | 4 min 15 s earlier |

A one-switch limit can lock in a poor first decision. In these two cases, requiring a minimum predicted gain worked better. We need more trips to establish whether three minutes is a good general threshold. [Daejeon rerun](sites/ev-routing/experiments/queue-switch-controls-daejeon-airport.json) · [Seoul rerun](sites/ev-routing/experiments/queue-switch-controls-seoul-gocheok.json)

A low battery can rule out switching entirely. When the simulated wait at the Seoul branch of the National Museum of Modern and Contemporary Art rose to 25 minutes, a car arriving with 6.04% charge had to wait. It could not reach an alternative with 5% remaining. A car arriving with 7.04% could divert to the Korea Federation of Banks and finish **21 min 39 s earlier**.

In a separate 60-case test, a policy that preserved access to a backup charger increased the number of cases with a reachable alternative from 37 to 58. It added an average of 3 min 17 s compared with time-first replanning. [Sudden queue increase](sites/ev-routing/experiments/queue-arrival-shock.json) · [Backup policy comparison](sites/ev-routing/experiments/queue-policy-guarded.json)

## What should the planner recommend?

Our default recommendation minimizes **driving, waiting and charging time while preserving the required battery reserve**. Showing the price alongside the fastest plan lets a driver decide how much delay is worthwhile. If queues change on the road, the planner should check both the predicted gain and the battery needed to reach a backup charger.

The three solvers agreed within the **candidate roads, fixed waits and battery grid** we supplied. Real energy consumption varies with speed, temperature and grade. A popular recommendation can also create its own queue. A useful next experiment would share expected arrival times and reservations across drivers, then measure both total waiting time and the longest wait any driver experiences.

<a name="run"></a>

## Run the project locally

The previews below show English translations of the controls. The running application uses Korean, and the base map retains local place names.

### Compare all four algorithms without the nationwide dataset

You need Git and Python 3.11 or later. The demo uses the Python standard library and the candidate graphs in this repository. No API key is required. If you have already cloned the repository, run the last command from its root.

```shell
git clone https://github.com/zugzwang24/Algorithm.git
cd Algorithm
python sites/ev-routing/serve.py --landmarks-only
```

Keep the terminal open and [**open the landmark demo**](http://127.0.0.1:8765/landmarks.html). It starts with Jeonju Station → Mokpo Station. Choose one of 12 trips and adjust the initial charge, reserve at each charging stop, power curve, battery step and queue seed. The dark button on the right reruns all four algorithms. The [separate precision benchmark](sites/ev-routing/run_tenth_grid_benchmark.py) supports a 0.1-percentage-point step.

![English preview of the Jeonju to Mokpo comparison. The four rows show trip time, charging stops, expanded states, generated candidates and search time.](docs/images/landmark-comparison.png)

### Explore the nationwide map

The roughly 2 GB road database and charger CSV files are excluded from Git. Follow the [nationwide data setup guide](sites/ev-routing/README.md#data-setup), stop the previous server with `Ctrl+C` and run the full server.

```shell
python sites/ev-routing/serve.py
```

[**Open the nationwide map**](http://127.0.0.1:8765/) and use the dark button below the seed selector to compare routes from Seoul Station to Gocheok Sky Dome. The map considers up to 12 candidate stations and allows at most one charging stop. It compares the fastest and lowest-cost plans for Dijkstra, standard A\* and Greedy Best-First. You can also run all ten seeds or watch queues change as the car moves. Use the landmark demo for multiple stops and Incremental Charging A\*.

<details>
<summary>Map preview and troubleshooting</summary>

![English preview of the map with time-first routes from Seoul Station to Gocheok Sky Dome and nearby charging stations.](docs/images/national-route-map.png)

- `127.0.0.1` points to the computer running the server. Opening an HTML file directly bypasses the routing API. The base map needs an internet connection for tiles.
- If the default port is busy, append `--port 8766` to the command and [open port 8766](http://127.0.0.1:8766/). On Windows, the Python launcher also accepts `py -3` in place of `python`.
- The [full setup and experiment guide](sites/ev-routing/README.md) lists input files and commands for each experiment.

</details>

<a name="references"></a>

## Data and references

[Research report](sites/ev-routing/REPORT.md) · [All experiment outputs](sites/ev-routing/experiments/) · [Busan Station to Bulguksa parking area road alternatives](sites/ev-routing/experiments/busan-bulguksa-road-traces.geojson) · [Earlier campus walking project](docs/campus-walk.md)

### Reproduce the figures

We generated Figures 1–4 from the experiments in this repository. Figure 1 reconstructs both routes from the archived graph and computes the time spent on each segment. Figures 2–4 aggregate the archived case records. The [plotting script](docs/plot_ev_results.py) uses Pillow. If it cannot locate a supported font, set `EV_FONT` and `EV_FONT_BOLD` to the regular and bold font file paths.

```shell
python -m pip install Pillow
python docs/plot_ev_results.py
```

### Related work

[Baum et al.](https://doi.org/10.1287/trsc.2018.0889) proposed CHArge to minimize total EV trip time under conditions including variable charging rates. [Bruni et al.](https://doi.org/10.1002/net.22251) represented nonlinear charging on a graph with layers for battery levels. Our project implements two ways to represent charging on candidate roads in South Korea. We compared enumerating departure levels with charging one step at a time, measuring both stop-by-stop plans and solver runtime under identical inputs.

1. E. W. Dijkstra (1959). [A note on two problems in connexion with graphs][dijkstra]. *Numerische Mathematik*, 1, 269–271.
2. P. E. Hart, N. J. Nilsson, B. Raphael (1968). [A Formal Basis for the Heuristic Determination of Minimum Cost Paths][astar]. *IEEE Transactions on Systems Science and Cybernetics*, 4(2), 100–107.
3. M. Baum, J. Dibbelt, A. Gemsa, D. Wagner, T. Zündorf (2019). [Shortest Feasible Paths with Charging Stops for Battery Electric Vehicles](https://doi.org/10.1287/trsc.2018.0889). *Transportation Science*, 53(6), 1627–1655. [Author preprint](https://arxiv.org/abs/1910.09812)
4. M. E. Bruni, M. Cubillos, O. Jabali (2025). [Layered Graph Models for the Electric Vehicle Routing Problem With Nonlinear Charging Functions](https://doi.org/10.1002/net.22251). *Networks*, 85(1), 113–126.

Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL. We used snapshots of KEPCO files from Korea's Public Data Portal. Tariff estimates follow the [charging price guide on Korea's EV portal](https://ev.or.kr/nportal/evcarInfo/initEvcarChargePriceV2.do).

[dijkstra]: https://doi.org/10.1007/BF01386390
[astar]: https://doi.org/10.1109/TSSC.1968.300136
