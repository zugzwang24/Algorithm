# Walking routes at Korea University’s Sejong Campus

This earlier project compares shortest paths, detours after a closure, and longer routes that reduce the distance walked on stairs. It uses OSMnx to collect the OpenStreetMap (OSM) walking network around campus and saves a NetworkX `MultiDiGraph` as GraphML for use with Dijkstra’s algorithm and A*.

[Try the campus map](#compare-routes-in-the-browser) · [Return to the EV routing project](../README.md)

## Download the walking network

Use Python 3.11 or later. Run all commands in this guide from the repository root. These PowerShell examples call the virtual environment’s Python executable directly, so you can skip activation.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe download_walk_graph.py
```

If you use `uv`, you can set up the same environment with these commands.

```powershell
uv venv .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
.\.venv\Scripts\python.exe download_walk_graph.py
```

The first download requires internet access and may take several minutes, depending on the Overpass server. OSMnx logs requests to the console and caches successful responses in `.cache/osmnx/`. If the server returns an error, wait a few minutes and rerun the command.

### Coverage and options

- **Center.** The default coordinates are **36.6105229° N, 127.2887154° E**. [Nominatim](https://nominatim.openstreetmap.org/lookup?osm_ids=W227115256&format=jsonv2) gives this point for the [campus grounds in OSM](https://www.openstreetmap.org/way/227115256). The main gate is elsewhere.
- **Extent.** The default `--dist 1500` extends 1,500 m in each cardinal direction, forming a **roughly 3 km × 3 km bounding box**. This setting controls the download area. It imposes no circular radius or walking distance limit.
- **Connectivity.** OSMnx applies its `network_type="walk"` filter. With `retain_all=True`, the graph includes small disconnected components, so some pairs of nodes have no route between them.
- **Edges.** The graph preserves direction and parallel edges. OSMnx models walking in both directions by default. Each edge stores its `length` in meters.

```powershell
# Extend the box 2 km in each direction and save a separate graph.
.\.venv\Scripts\python.exe download_walk_graph.py --dist 2000 --output data/ku_sejong_walk_2km.graphml

# Supply the center as latitude followed by longitude.
.\.venv\Scripts\python.exe download_walk_graph.py --center 36.6105229 127.2887154 --output data/custom.graphml

# Fetch fresh data and replace the existing graph and metadata.
.\.venv\Scripts\python.exe download_walk_graph.py --no-cache --overwrite
```

The default `data/` directory sits beside the script. Relative paths passed to `--output` resolve from the current working directory. If either the GraphML file or its metadata already exists, the script requires `--overwrite` to replace it.

### Saved files

| Default file | Contents |
| --- | --- |
| `data/ku_sejong_walk.graphml` | Node coordinates, connections, edge lengths in meters, path geometry, and OSM attributes |
| `data/ku_sejong_walk.metadata.json` | UTC save time, download settings, library versions, node and directed edge counts, and component sizes |

The timestamp records when the script saved the files. OSM data may be older, especially when a request uses a cached response. **Reuse the same GraphML file** when comparing algorithms.

Graph simplification preserves curves and segment lengths. It also keeps nodes tagged as entrances, barriers, or crossings and nodes where walking conditions change. Attributes such as `foot`, `access`, `surface`, `incline`, and `wheelchair` appear only where OSM provides them. These tags alone cannot establish access rights or wheelchair accessibility. Field checks for entrances and missing paths, and routing costs based on access restrictions, remain future work.

### Load the graph offline

Run this Python snippet from the repository root after downloading the graph.

```python
import osmnx as ox

graph = ox.io.load_graphml("data/ku_sejong_walk.graphml")
print(graph.number_of_nodes(), graph.number_of_edges())

node_id = next(iter(graph.nodes))
node = graph.nodes[node_id]
print("Latitude", node["y"], "Longitude", node["x"])

for u, v, key, attributes in graph.edges(keys=True, data=True):
    # Parallel edges between u and v have distinct keys.
    print(u, v, key, attributes["length"])
    break
```

Use `length` as the edge weight for shortest-distance routing. Node coordinates `x` and `y` represent longitude and latitude in degrees, so raw coordinate differences cannot give distances in meters. Preserve parallel edges during the search or define an explicit rule for choosing among them.

## Find a detour after a random closure

[simulate_incident.py](../simulate_incident.py) uses the saved graph offline.

1. Pick two distinct nodes at random from the largest strongly connected component, or supply both node IDs.
2. Find a shortest path with each of the project’s implementations of Dijkstra and A*.
3. Select one edge uniformly at random **from Dijkstra’s original route**. This guarantees the closure affects that route.
4. Close the physical segment in both directions and rerun both searches from the original starting point.
5. Save the distances, node expansions, search times, and exact node and edge sequences before and after the closure to JSON.

```powershell
# Run the default scenario and replace any previous result.
.\.venv\Scripts\python.exe -X utf8 simulate_incident.py --seed 42 --overwrite

# Sample new endpoints and a new closure.
.\.venv\Scripts\python.exe -X utf8 simulate_incident.py --seed 7 --output data/incident_seed7.json

# Fix both endpoints using node IDs from the original campus graph.
.\.venv\Scripts\python.exe -X utf8 simulate_incident.py --source 9826247435 --target 4637195833 --seed 42 --output data/fixed_trip.json

# Close only the selected directed edge.
.\.venv\Scripts\python.exe -X utf8 simulate_incident.py --directed-only --output data/one_direction.json
```

Reuse the GraphML file, seed, and endpoint settings to reproduce a scenario. The seed also controls automatic endpoint selection. To vary only the closure, fix `--source` and `--target` and change `--seed`. The JSON includes the graph’s SHA-256 hash. Execution times can vary between runs.

By default, a closure blocks **one physical segment in both directions**. OSMnx represents the return trip as a separate directed edge. Even if its key differs, the router blocks that reverse edge when the set of OSM IDs and the full coordinate sequence match the selected segment in either direction. Other parallel paths stay open. If the OSM ID is missing, the router blocks only the selected edge.

The search skips blocked edges and leaves both the GraphML file and the in-memory graph intact. If no detour exists, it returns `found=false`, `distance_m=null`, and empty path lists. The simulation recomputes the entire trip from the same origin each time. It does not track a pedestrian in motion.

### Search implementation and metrics

[routing.py](../routing.py) implements the priority queue with `heapq`, updates tentative distances, and reconstructs paths using `(u, v, key)`. The tests use NetworkX shortest paths as a reference. Both algorithms share the search loop.

- **Dijkstra** prioritizes the distance traveled so far, `g(n)`.
- **A\*** prioritizes `g(n) + h(n)`. The heuristic `h(n)` scales the great-circle distance to the destination in meters. Preprocessing chooses a scale that satisfies `scale × great-circle distance between endpoints ≤ length` for every edge. This prevents overestimation even when edge lengths are artificially short. A scale of zero reduces the search to Dijkstra.
- `expanded_nodes` counts nodes processed after the queue discards stale entries. It includes the destination.
- `relaxed_edges` counts successful updates to a shorter distance.
- `elapsed_ms` includes search, heuristic evaluation, and path reconstruction. It excludes file I/O, graph preprocessing, incident selection, and JSON output. One run cannot establish a general speed advantage.

### Example with seed 42

The original campus graph produced these results when the simulation closed `(9826247436, 9826247440, 0)` and its reverse.

| Scenario | Distance (m) | Nodes expanded by Dijkstra | Nodes expanded by A* |
| --- | ---: | ---: | ---: |
| Before closure | 1,526.89 | 2,930 | 780 |
| After closure | 1,533.13 | 2,936 | 791 |

The detour added **6.24 m**. The default output is `data/incident_result.json`. Downloading a newer version of the network may change the results.

### Run the tests

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

The routing tests compare shortest distances on small graphs with NetworkX. They cover parallel paths, mismatched reverse-edge keys, unreachable destinations, identical endpoints, zero-cost edges, rejection of negative and nonfinite lengths, and preservation of the original graph.

## Balance walking distance and stairs

[pareto_routing.py](../pareto_routing.py) minimizes **total distance** and **distance on stairs**. It discards a route if another route is at least as good on both measures and strictly better on one. It returns one representative route per Pareto-optimal cost pair, or an empty list if the destination is unreachable. Edge keys distinguish parallel paths even when their coordinates coincide.

The multiobjective Dijkstra search considers shorter paths first, breaking ties in favor of less distance on stairs. It skips a candidate when a previously processed path to the same node covers at most the same distance with no more stairs.

The router rounds each edge length to the nearest integer micrometer before summing. For an edge tagged `highway=steps` in OSM, its entire length counts toward the stair distance. A result of **0 m on stairs** means the route contains no mapped stair segments. The model omits step counts, slopes, and curbs.

```powershell
# Print the Pareto routes and their node and edge sequences for two campus nodes.
.\.venv\Scripts\python.exe -X utf8 route_pareto.py --campus-only --source 11834945261 --target 9101351910

# Compare the campus and full graphs using the same 200 ordered pairs.
.\.venv\Scripts\python.exe -X utf8 benchmark_pareto.py --pairs 200 --seed 42 --repeats 5 --overwrite
```

Both commands read the saved GraphML file offline. With `--campus-only`, the single-route query uses only edges entirely inside the [OSM campus boundary](../campus_boundary.geojson). Omit the flag to use the entire graph.

The benchmark samples 200 ordered pairs from the largest strongly connected component on campus and uses the same pairs for both graphs. It runs five searches per pair on each graph and computes the median for each pair. It then reports the median and 95th percentile (P95) of those medians. P95 is the value at rank `ceil(0.95 × pair count)` in ascending order, counting from one.

Timing includes search and path reconstruction. It excludes file reads, boundary filtering, router setup, warm-up, and output. The default `data/pareto_benchmark.json` records the input hashes, node pairs, cost combinations, and search times.

## Compare routes in the browser

The [campus site](../sites/campus-walk/dist/) includes its own walking network. You can skip the download and run the server directly from the repository root using Python’s standard library. If the EV demo is already using port 8765, stop it with `Ctrl+C` or use another port for the campus map.

```powershell
python -m http.server 8765 --bind 127.0.0.1 --directory sites/campus-walk/dist
```

Open the [local campus map](http://127.0.0.1:8765/). Searches run in the browser. Choose endpoints by name or click the map for places missing from the search results. The site connects each selection to a nearby walking node.

Compare the shortest route with alternatives that reduce stair distance. The site shows total distance, stair distance, estimated walking time, and computation time for both search methods. You can switch between campus and a **10 km × 10 km** area around it. Selecting a place outside campus expands the search area when needed.

To rebuild the site’s network, download a separate graph extending 5 km in each cardinal direction and export it to the site.

```powershell
.\.venv\Scripts\python.exe -X utf8 download_walk_graph.py --dist 5000 --output data/ku_sejong_walk_5km.graphml
.\.venv\Scripts\python.exe -X utf8 sites/campus-walk/export_data.py
```

## References and data

- [OSMnx API reference](https://osmnx.readthedocs.io/en/stable/user-reference.html)
- [Boeing (2017), OSMnx](https://doi.org/10.1016/j.compenvurbsys.2017.05.004)
- © OpenStreetMap contributors. [Open Database License and attribution](https://www.openstreetmap.org/copyright)
