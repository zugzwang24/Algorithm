# EV routing guide

Use the landmark demo to compare how four algorithms choose roads, charging stops, and the amount of energy to buy. The nationwide map lets you choose your own endpoints. Both use OpenStreetMap (OSM) roads in South Korea and charging station data from Korea Electric Power Corporation (KEPCO).

The fastest plan minimizes **driving time + waiting time + charging time**. Separate experiments measure charging costs and the effects of changing queues.

[Project overview](../../README.md) · [Research report](REPORT.md) · [Raw results](experiments/) · [Nationwide data setup](#data-setup)

## 1. Run the landmark demo

With Git and Python 3.11 or later installed, run these commands in PowerShell. If you already have the repository, run only the last command from its root.

```powershell
git clone https://github.com/zugzwang24/Algorithm.git
Set-Location Algorithm
python sites/ev-routing/serve.py --landmarks-only
```

Leave the terminal open and go to the [multi-stop landmark demo](http://127.0.0.1:8765/landmarks.html). The demo uses [two bundled road networks](experiments/multistop-landmark-networks.json) in southwestern Korea and along the east coast. **No nationwide database, API key, or additional Python packages are required.** The address `127.0.0.1` refers to the computer running the server. Press `Ctrl+C` in the terminal to stop it.

### Read the first result

The page automatically runs **Jeonju Station → Mokpo Station**. The controls are in Korean. Use the [English preview](../../docs/images/landmark-comparison.png) to identify the fields. They show, in order, the trip, starting state of charge (25%), minimum reserve at the charger (5%), charging profile (power tapers from 80%), battery step (1 percentage point), and queue seed (4). Change any setting and press the button at the end of the form to compare all four algorithms again.

| Algorithm | Charging stop | Energy added | Trip time |
| --- | --- | ---: | ---: |
| Dijkstra, standard A*, incremental charging A* | Hanok Village public parking lot | 24.992 kWh | 3 h 11 min 6 s |
| Greedy Best-First | Hanok Village public parking lot | 27.104 kWh | 3 h 50 min 58 s |

All four methods choose the same station. The driving legs and the amount of energy purchased explain the difference in arrival time. In the results table, the **second column** gives the estimated trip time, including waits and charging. The **last column** gives the server’s computation time for that query.

<a name="map"></a>

## 2. Open the nationwide map and driving simulation

To choose arbitrary endpoints, the server needs a local road database and matching station files. The repository excludes these large files and separately distributed source data. Follow the [setup instructions](#data-setup) to build them.

| File in `data/ev/processed/` | Purpose |
| --- | --- |
| `road-graph.sqlite` | **Required.** Drivable OSM roads, travel directions, and turn restrictions. The experiment used a database of about 2.03 GB. |
| `kepco-chargers-with-coordinates.csv` | **Required.** Station and charger IDs, coordinates, and rated power. |
| `station-connections.csv` | **Required.** Station entry and exit links matched to this road database. |
| `osm-places.csv` | Optional. Adds OSM place names to the built-in search for common places, stations, and coordinates. |

Stop the landmark-only server if it is running, then start the full server from the repository root.

```powershell
python sites/ev-routing/serve.py
```

Open the [nationwide map](http://127.0.0.1:8765/) and use the [English map preview](../../docs/images/national-route-map.png) to locate the controls.

| View | What to try |
| --- | --- |
| [Nationwide map](http://127.0.0.1:8765/) | Search for places, enter coordinates, or click the map to set both endpoints. Choose a vehicle and starting charge, then use the primary comparison button. Results include stops, energy added, arrival charge, driving, waiting and charging times, and estimated fees. The default trip is Seoul Station → Gocheok Sky Dome with 9% charge and seed 2. |
| [Ten-seed comparison](http://127.0.0.1:8765/) | Use the second comparison button to compare the fastest and cheapest plans on the same candidate network for ten queue seeds. Check the chart, mean and maximum differences, then inspect each plan’s station and energy in the table. |
| [Search demonstration](http://127.0.0.1:8765/#search-demo) | Step through nodes, roads, and battery states on a small synthetic network. Compare the candidates explored with the final route. |
| [Landmark experiment](http://127.0.0.1:8765/landmarks.html) | Run all four algorithms with multiple charging stops on 12 trips, counting each direction separately. This page also works on the full server. |
| [Changing queues](http://127.0.0.1:8765/#queue-study) · [Queue spike on arrival](http://127.0.0.1:8765/#queue-arrival-shock) | Compare completed trips with and without station changes. See how the charge left on arrival affects the decision to divert. |

For processed data in another folder, run `python sites/ev-routing/serve.py --data-dir "D:\ev\processed"`. If the default port is busy, append `--port 8766` and update the links accordingly. The server computes routes locally. The OSM background tiles require internet access. Open the site through the server so the browser can reach the Python routing API. Opening `web/index.html` directly skips that connection.

<a name="algorithms"></a>

## 3. Interpret the algorithms and inputs

The **nationwide map** compares routes between arbitrary coordinates with at most one charging stop. Dijkstra, standard A*, and Greedy Best-First use the same OSM road segments and up to 12 candidate stations to compare trip time and charging cost.

The **landmark experiment** combines precomputed road segments into trips with multiple charging stops. It adds a fourth algorithm, incremental charging A*.

| Multi-stop algorithm | How it chooses the next state |
| --- | --- |
| Dijkstra | Expands the state with the least elapsed time `g`. It provides the minimum-time baseline under the same constraints. |
| Standard A* | Minimizes `g + h`, where `h` is a lower bound on remaining driving and required charging time. At each station it pairs feasible departure charge levels with outgoing roads. |
| Greedy Best-First | Minimizes `h` alone. Ignoring time already spent can yield a quick answer but a longer trip. |
| Incremental charging A* | Uses the same priority as standard A* but separates **charge one more step** from **depart now**. Outgoing roads share charging states. The algorithm adds the wait once when charging starts, then merges consecutive charging steps into one stop during path reconstruction. |

### Vehicle and battery

The Kia Ray EV with 14-inch wheels has a 35.2 kWh battery and a combined efficiency of 5.1 km/kWh. Its stated fast-charge time of about 40 minutes from 10% to 80% implies an average power of about 37 kW. The model uses the lower of the vehicle limit and charger rating. [Kia specifications](https://www.kia.com/kr/vehicles/ray-ev/specification) · [Owner’s manual](https://ownersmanual.kia.com/full_pdf/TAMEV/2027/ko_KR)

The tapering experiment caps power at 25 kW from 80% and 15 kW from 90%. These assumed limits have yet to be calibrated against measured data. The map’s custom vehicle profile uses 0.18 kWh/km and a 150 kW limit.

**Grid spacing** sets the resolution of the battery state. The default step is 1 percentage point. The landmark page also offers 0.5 percentage points, and the experiment scripts and command line support 0.1 percentage points. **Reserve** sets a minimum charge. Vehicles must arrive at the destination with at least 5%. On the landmark page, choose 0% or 5% as the minimum charge when starting a charging session.

### Cost and optimality

The map shows the fastest and cheapest plans in the same result card. The [multi-stop cost experiment](experiments/multistop-time-price-comparison.json) applies the [archived KEPCO member rates](web/charging-tariff.json) by charger power rating to energy purchased during the trip. It compares the cheapest plan, the fastest plan, and the cheapest plan within five minutes of the fastest. Estimates exclude live operator pricing, roaming fees, and tolls.

For a fixed candidate network, battery grid, and seed, Dijkstra and both A* variants minimize multi-stop trip time. They break ties in favor of fewer charging stops. Plans tied on both measures can still differ in route or energy purchased. On the nationwide map, “no route” means the search found no feasible plan within the roads, stations, and search limits it considered.

## 4. Simulate changing queues and rerouting

On the nationwide map, compare routes, open the section for changing waits during the drive, and start automatic playback. Every two simulated minutes, the model updates all stations. Each vehicle sees the same wait for a given station, seed, and simulated time, regardless of its route.

- **Independent draws** replace the wait at each update.
- **Persistent queues** process two minutes of outstanding work. Each update has a 25% chance of adding another 3–12 minutes of work.

Both models simulate waits without live occupancy data or forecasts.

### Compare complete trips

The full-trip experiment runs separately from map playback. In the driving policy comparison section, enable the option that considers arrival charge and backup stations, then run the selected seed to completion. All three policies share a clock. The results compare trip time, charging cost, and station changes.

1. **Keep the original plan.** Drive to the planned station and accept the wait on arrival.
2. **Replan for the earliest arrival.** Use the current location, heading, remaining charge, and updated waits to pick the plan with the earliest estimated arrival.
3. **Preserve a backup option.** Prefer a station where the vehicle could skip charging and still reach another station with 5% remaining. Require at least three minutes of expected savings to switch between equally viable options. Just before joining the queue, check the available charge and potential time savings again. The vehicle may divert once at that point. Joining the queue fixes the wait.

Across **60 scenarios** (3 trips × 2 queue models × 10 seeds), the reserve-aware policy made a backup station reachable more often and halved the number of switches. Trips took **3 min 17 s longer on average** than with earliest-arrival replanning.

| Policy | Backup reachable at the final charging stop | Total station changes |
| --- | ---: | ---: |
| Earliest-arrival replanning | 37 of 60 | 26 |
| Reserve-aware replanning | 58 of 60 | 13 |

In a separate controlled test, the wait at the National Museum of Modern and Contemporary Art, Seoul, jumped to 25 minutes. The vehicle waited when it arrived with 6.04% charge. With 7.04%, it diverted to the Korea Federation of Banks and arrived **21 min 39 s earlier**.

The backup search considers up to six nearby stations within 20 km straight-line distance and at most 7,500 states per candidate. The model omits real-time availability, climate control energy use while parked, and concurrent recommendations or reservations for multiple drivers.

[Baseline trips](experiments/queue-policy-finish.json) · [Reserve-aware policy](experiments/queue-policy-guarded.json) · [Queue spike on arrival](experiments/queue-arrival-shock.json)

### Test the switching threshold

A follow-up changed only the switching threshold in the basic replanning policy. On [Daejeon Station → Cheongju International Airport](experiments/queue-switch-controls-daejeon-airport.json) with independent draws and seed 2, accepting any predicted gain led to five switches and a finish **11 min 54 s later** than the original plan. Requiring at least three minutes of expected savings prevented all switches and matched the original arrival time.

On [Seoul Station → Gocheok Sky Dome](experiments/queue-switch-controls-seoul-gocheok.json) with persistent queues, the same threshold produced one switch and saved **4 min 15 s**. These two trips alone cannot establish a general threshold.

<a name="data-setup"></a>

## 5. Prepare the nationwide data

<a name="sources"></a>

### Source files

Download the KEPCO CSV files from Korea’s public data portal. The site reads these files locally and makes no live KEPCO API calls. Use the versions below to reproduce the original results. Newer releases may have different filenames, columns, or row counts. All paths are relative to the repository root.

| Source | Local path | Data used |
| --- | --- | --- |
| [Geofabrik South Korea OSM extract](https://download.geofabrik.de/asia/south-korea/) | `data/ev/raw/osm/south-korea-261128.osm.pbf` | Road network as of 2026-11-28 UTC |
| [KEPCO station locations](https://www.data.go.kr/data/15102458/fileData.do) | `data/ev/raw/chargers/kepco-stations-20251231.csv` | Coordinates and addresses |
| [KEPCO charger capacity](https://www.data.go.kr/data/15039557/fileData.do) | `data/ev/raw/chargers/kepco-charger-capacity-20240603.csv` | Station IDs, charger IDs, and rated power |
| [KEPCO charger codes](https://www.data.go.kr/data/15114166/fileData.do) | `data/ev/raw/chargers/kepco-charger-codes-20230531.csv` | Usage classifications, including public use |

<a name="preprocessing"></a>

### Build the nationwide map

Run the following in Windows PowerShell. Only preprocessing requires the [additional packages](requirements.txt). Both servers use Python’s standard library. On macOS and Linux, the equivalent virtual environment executable is `sites/ev-routing/.venv/bin/python`.

```powershell
python -m venv sites/ev-routing/.venv
$py = './sites/ev-routing/.venv/Scripts/python.exe'
& $py -m pip install -r sites/ev-routing/requirements.txt

& $py sites/ev-routing/join_chargers.py
& $py sites/ev-routing/build_graph.py
& $py sites/ev-routing/prepare_station_usage.py
& $py sites/ev-routing/match_chargers.py
& $py sites/ev-routing/extract_places.py
& $py sites/ev-routing/serve.py
```

1. [Join the KEPCO files](join_chargers.py) by station ID to associate each charger’s rated power with its coordinates.
2. [Build the graph](build_graph.py) in SQLite from OSM nodes, road segments, and estimated travel times by direction. The script preserves existing databases. Use `--output` to specify a new file.
3. [Classify station use](prepare_station_usage.py) by matching both station and charger IDs against the public-use codes. This produces `kepco-station-usage.csv`.
4. [Connect stations to roads](match_chargers.py) by checking parking lot and driveway geometry, permitted travel directions, and road connectivity. The file `station-connections.csv` records road endpoints and permitted entry and exit directions. The file `station-connection-candidates.csv` lists the candidates and reasons for each decision. Routing enforces static turn restrictions at single intersections. Coverage of restrictions involving several roads or specific times of day is incomplete.
5. [Build the place index](extract_places.py) by saving OSM names and coordinates to `osm-places.csv`. [OpenStreetMap attribution and license](https://www.openstreetmap.org/copyright)

<a name="snapshot"></a>

### Check the experiment snapshot

The road graph contains **9,523,275 nodes** and **18,826,175 directed edges**. Joining the KEPCO coordinates and rated power data produced the following counts.

| Road connection status | Stations | Chargers |
| --- | ---: | ---: |
| Automatically connected | 476 | 762 |
| Pending review | 3,958 | 9,194 |
| Unmatched | 58 | 167 |
| **Total** | **4,492** | **10,123** |

The map routes through automatically connected stations only. Four matches used OSM charging points. The remaining 472 relied on inferred driveway access. Of the 476 stations, 463 had a public-use code. These figures cover the matched dataset only. They establish neither a nationwide station count nor verified on-site access. See the [station access audit](experiments/station-access-audit.json).

## 6. Reproduce the experiments

The following single query and incremental charging A* benchmark run **without nationwide data**. The sample trip runs from Daejeon City Hall to Busan City Hall. Add `--max-stops 1` to the first command to allow at most one charging stop.

```powershell
python sites/ev-routing/multi_stop_optimizer.py sites/ev-routing/experiments/ray-multi-stop-daejeon-busan.json --algorithm incremental-astar --seed 4
python sites/ev-routing/run_incremental_charge_benchmark.py --output sites/ev-routing/experiments/incremental-recheck.json
```

### Results and raw data

| Research question | Finding |
| --- | --- |
| Is the nearest station fastest? | In the [one-stop landmark comparison](experiments/landmark-nearest-comparison.json), 70 cases had seeded waits and at least two feasible choices. The nearest station matched the fastest plan in 19 cases. The mean gap was 29 min 44 s. |
| How do the algorithms compare with multiple stops? | The [original comparison](experiments/multistop-stop-tiebreak-comparison.json) and [incremental charging A* benchmark](experiments/incremental-charge-comparison.json) cover 1,738 runs. Each combination of trip, battery level, and waiting conditions counts as a separate run. |
| Do the results hold in two independent regions? | In the [landmark battery study](experiments/battery-sensitivity-landmarks.json), Dijkstra and both A* variants agreed on minimum time and stop count in all 2,376 cases (12 directional trips × 3 initial charge levels × 11 wait scenarios × 6 models). Across 277 multi-stop cases with a 5% reserve, tapering, and 1 percentage point per step, median query time was 112.86 ms for standard A* and 6.97 ms for incremental charging A*. |
| How does a finer battery grid affect the result? | In [396 cases across three grids](experiments/landmark-tenth-grid-comparison.json), reducing the step from 1 to 0.5 percentage points shortened 272 trips and left 124 unchanged. Reducing it from 0.5 to 0.1 shortened every trip, by 22.6 s on average and up to 57.7 s. Median query time for incremental charging A* rose from 12.28 to 63.62 ms. |
| What changes with road type and candidate count? | A separate [batch experiment](experiments/road-profile-performance.json) compares motorway preference, toll-free preference, and minimum time across battery levels and candidate counts. See the [regional time and distance alternatives](experiments/landmark-road-alternatives-comparison.json) and [road traces from Busan Station to the Bulguksa parking lot](experiments/busan-bulguksa-road-traces.geojson). |
| How much can a small delay save? | In the [time and charging cost comparison](experiments/multistop-time-price-comparison.json), allowing up to five extra minutes saved about KRW 106 and added 22 seconds per trip on average across 1,738 cases. |
| How did changes to road search affect early motorway failures? | Compare the [initial run](experiments/charging-strategies.json), [revised road search](experiments/charging-strategies-after.json), and [revised station exit search](experiments/charging-strategies-with-exit-recovery.json). These runs used the original 60 kWh vehicle model. |

### Run the batch comparisons

The original inputs for the [three-algorithm comparison](run_multi_stop_algorithm_comparison.py) include two bundled candidate networks. These PowerShell commands write separate JSON files. The [charging cost comparison](run_charging_tradeoff_comparison.py) and [battery experiments](run_battery_sensitivity.py) that vary charger power also need the joined KEPCO charger CSV.

```powershell
$exp = 'sites/ev-routing/experiments'
$networks = @("$exp/multistop-existing-networks.json", "$exp/multistop-regional-network.json")
python sites/ev-routing/run_multi_stop_algorithm_comparison.py @networks --output "$exp/algorithm-recheck.json"

# Both commands below also require the processed KEPCO charger CSV.
python sites/ev-routing/run_charging_tradeoff_comparison.py @networks --output "$exp/price-recheck.json"
python sites/ev-routing/run_battery_sensitivity.py --suite landmarks --output "$exp/landmark-recheck.json"
```

Run `python sites/ev-routing/run_tenth_grid_benchmark.py` for the [0.1 percentage point experiment](run_tenth_grid_benchmark.py). It reads the bundled candidate networks and archived results for the two coarser grids (1 and 0.5 percentage points), then **overwrites** `landmark-tenth-grid-comparison.json`.

Other scripts [compare one stop with multiple stops](run_multi_stop_benchmark.py), [rebuild the two regional networks](build_landmark_networks.py), and [audit station access](audit_station_access.py). Rebuilding regional road candidates requires the nationwide graph and station connections.

### Rerun the queue simulations

Keep the nationwide map server running. In a second terminal with Node.js installed, run the desired experiment. The commands below **overwrite the corresponding result JSON files** at their default paths.

```powershell
node sites/ev-routing/run_queue_policy_benchmark.mjs http://127.0.0.1:8765
node sites/ev-routing/run_guarded_queue_benchmark.mjs
node sites/ev-routing/run_arrival_queue_shock.mjs
node sites/ev-routing/run_switch_control_cases.mjs http://127.0.0.1:8765 daejeon-airport
```

**Query time** measures elapsed time for search and path reconstruction on a prepared candidate network. It excludes graph construction and rendering and does not measure CPU utilization. See the [research report](REPORT.md) and each experiment’s JSON settings for candidate selection, hardware, repetitions, and failure cases.
