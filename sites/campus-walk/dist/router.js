(() => {
  "use strict";

  const MICROMETERS_PER_METER = 1_000_000;

  class MinHeap {
    constructor(compare) {
      this.items = [];
      this.compare = compare;
    }

    get size() {
      return this.items.length;
    }

    push(item) {
      const { items, compare } = this;
      let index = items.length;
      items.push(item);
      while (index > 0) {
        const parent = Math.floor((index - 1) / 2);
        if (compare(items[parent], item) <= 0) break;
        items[index] = items[parent];
        index = parent;
      }
      items[index] = item;
    }

    pop() {
      const { items, compare } = this;
      const first = items[0];
      const last = items.pop();
      if (items.length === 0) return first;

      let index = 0;
      while (index * 2 + 1 < items.length) {
        const left = index * 2 + 1;
        const right = left + 1;
        const child = right < items.length && compare(items[right], items[left]) < 0 ? right : left;
        if (compare(last, items[child]) <= 0) break;
        items[index] = items[child];
        index = child;
      }
      items[index] = last;
      return first;
    }
  }

  function toRoute(label) {
    const nodes = [label.node];
    const edges = [];
    for (let current = label; current.previous; current = current.previous) {
      edges.push(current.edge);
      nodes.push(current.previous.node);
    }
    return {
      distanceM: label.distance / MICROMETERS_PER_METER,
      stairsM: label.stairs / MICROMETERS_PER_METER,
      nodes: nodes.reverse(),
      edges: edges.reverse(),
    };
  }

  class CampusRouter {
    constructor(data) {
      this.nodeCount = data.nodes.length;
      this.adjacency = {
        campus: Array.from({ length: this.nodeCount }, () => []),
        full: Array.from({ length: this.nodeCount }, () => []),
      };
      this.inCampus = new Uint8Array(this.nodeCount);
      for (const [index, edge] of data.edges.entries()) {
        const [source, node, distance, isStairs, campusInside] = edge;
        const arc = { node, distance, stairs: isStairs ? distance : 0, edge: index };
        this.adjacency.full[source].push(arc);
        if (campusInside) {
          this.adjacency.campus[source].push(arc);
          this.inCampus[source] = 1;
          this.inCampus[node] = 1;
        }
      }
    }

    search(source, target, scope = "campus") {
      const isNode = (node) => Number.isInteger(node) && node >= 0 && node < this.nodeCount;
      if (!isNode(source) || !isNode(target)) {
        throw new RangeError("출발점과 도착점은 보행망에 있는 정점이어야 합니다.");
      }
      if (scope !== "campus" && scope !== "full") {
        throw new RangeError("검색 범위는 교내 또는 주변 보행망이어야 합니다.");
      }
      if (scope === "campus" && (!this.inCampus[source] || !this.inCampus[target])) {
        return {
          shortest: null,
          routes: [],
          stats: { paretoExpanded: 0, shortestExpanded: 0, paretoMs: 0, shortestMs: 0 },
        };
      }

      const adjacency = this.adjacency[scope];
      const distanceStarted = performance.now();
      const shortest = this.#shortestPath(adjacency, source, target);
      const shortestMs = performance.now() - distanceStarted;
      const paretoStarted = performance.now();
      const pareto = this.#paretoPaths(adjacency, source, target);
      return {
        shortest: shortest.route,
        routes: pareto.routes,
        stats: {
          paretoExpanded: pareto.expanded,
          shortestExpanded: shortest.expanded,
          paretoMs: performance.now() - paretoStarted,
          shortestMs,
        },
      };
    }

    #shortestPath(adjacency, source, target) {
      const heap = new MinHeap((a, b) => a.distance - b.distance || a.order - b.order);
      const distances = new Float64Array(this.nodeCount).fill(Infinity);
      let order = 0;
      let expanded = 0;
      distances[source] = 0;
      heap.push({ node: source, distance: 0, stairs: 0, order: order++ });

      while (heap.size > 0) {
        const label = heap.pop();
        if (distances[label.node] !== label.distance) continue;
        expanded++;
        if (label.node === target) return { route: toRoute(label), expanded };

        for (const arc of adjacency[label.node]) {
          const distance = label.distance + arc.distance;
          if (distance >= distances[arc.node]) continue;
          distances[arc.node] = distance;
          heap.push({
            node: arc.node,
            distance,
            stairs: label.stairs + arc.stairs,
            order: order++,
            edge: arc.edge,
            previous: label,
          });
        }
      }
      return { route: null, expanded };
    }

    #paretoPaths(adjacency, source, target) {
      const heap = new MinHeap(
        (a, b) => a.distance - b.distance || a.stairs - b.stairs || a.order - b.order,
      );
      const bestStairs = new Float64Array(this.nodeCount).fill(Infinity);
      const routes = [];
      let order = 0;
      let expanded = 0;
      heap.push({ node: source, distance: 0, stairs: 0, order: order++ });

      while (heap.size > 0) {
        const label = heap.pop();
        const goalStairs = bestStairs[target];
        // Previously expanded labels have no greater distance. Equal or longer
        // stair lengths at the same node cannot improve any continuation.
        if (label.stairs >= bestStairs[label.node] || label.stairs >= goalStairs) continue;
        bestStairs[label.node] = label.stairs;
        expanded++;
        if (label.node === target) {
          routes.push(toRoute(label));
          if (label.stairs === 0) break;
          continue;
        }

        for (const arc of adjacency[label.node]) {
          const stairs = label.stairs + arc.stairs;
          if (stairs >= bestStairs[arc.node] || stairs >= goalStairs) continue;
          heap.push({
            node: arc.node,
            distance: label.distance + arc.distance,
            stairs,
            order: order++,
            edge: arc.edge,
            previous: label,
          });
        }
      }
      return { routes, expanded };
    }
  }

  globalThis.CampusRouter = CampusRouter;
})();
