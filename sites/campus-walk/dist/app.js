(() => {
  "use strict";

  const data = globalThis.CAMPUS_DATA;
  const byId = id => document.getElementById(id);
  const host = byId("route-map");
  const message = byId("message");
  if (!data || !globalThis.CampusRouter || !globalThis.CampusMap) {
    message.textContent = "보행망을 불러오지 못했습니다. 페이지를 새로고침해 주세요.";
    return;
  }

  const router = new CampusRouter(data);
  const map = new CampusMap(host, data, { onPick: pickLocation });
  const fields = Object.fromEntries(["source", "target"].map(key => [key, {
    input: byId(key + "-input"),
    list: byId(key + "-list"),
    candidates: [],
    active: -1,
  }]));
  const points = { source: null, target: null };
  const marker = { source: "출발점", target: "도착점" };
  const placeTypes = {
    sample: "예시", building: "교내 장소", transport: "교통", landmark: "교내 장소",
    coordinates: "지도 지점", node: "보행망 정점",
  };
  const placeForNode = new Map();
  for (const place of data.places) {
    if (!placeForNode.has(place.node)) placeForNode.set(place.node, place);
  }
  const nodesById = new Map(data.nodes.map((node, index) => [String(node[0]), index]));
  const nWhole = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });
  const nOne = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 1 });
  const nThree = new Intl.NumberFormat("ko-KR", { minimumFractionDigits: 3, maximumFractionDigits: 3 });
  const results = byId("route-options");
  const routeButtons = [...document.querySelectorAll("[data-mode]")];
  const scopeButtons = [...document.querySelectorAll("[data-scope]")];
  const pickButtons = [...document.querySelectorAll("[data-pick]")];
  if (data.coverageKm) {
    const size = nOne.format(data.coverageKm);
    document.querySelector("[data-scope=full]").textContent = "주변 " + size + " × " + size + " km";
  }
  let scope = "campus";
  let picking = null;
  let report = null;
  let mode = "pareto";
  let selected = 0;

  function showMessage(text = "") {
    message.textContent = text;
  }

  function permitted(node) {
    return scope === "full" || !!router.inCampus[node];
  }

  function metersBetween(lon, lat, otherLon, otherLat) {
    const eastMeters = (otherLon - lon) * 111195 * Math.cos(lat * Math.PI / 180);
    const northMeters = (otherLat - lat) * 111195;
    return Math.hypot(eastMeters, northMeters);
  }

  function nearest(lon, lat, maximum = 150) {
    let node = null;
    let distance = maximum;
    for (let index = 0; index < data.nodes.length; index++) {
      if (!permitted(index)) continue;
      const [, x, y] = data.nodes[index];
      const current = metersBetween(lon, lat, x, y);
      if (current < distance) {
        node = index;
        distance = current;
      }
    }
    if (node === null) return null;
    const place = placeForNode.get(node);
    if (place && place.category !== "sample" && metersBetween(lon, lat, place.lon, place.lat) <= 30) {
      return place;
    }
    const [, x, y] = data.nodes[node];
    return { name: y.toFixed(5) + ", " + x.toFixed(5), node, category: "coordinates" };
  }

  function normalize(text) {
    return text.toLocaleLowerCase("ko-KR").replace(/\s+/g, "");
  }

  function suggestions(query) {
    const value = query.trim();
    const phrase = normalize(value);
    let exact = null;
    if (nodesById.has(value)) {
      const node = nodesById.get(value);
      if (permitted(node)) exact = { name: "OSM 정점 " + value, node, category: "node" };
    } else {
      const parts = value.match(/^(-?\d{1,3}(?:\.\d+)?)[,\s]+(-?\d{1,3}(?:\.\d+)?)$/);
      if (parts) {
        const first = Number(parts[1]), second = Number(parts[2]);
        const [lat, lon] = Math.abs(first) <= 90 ? [first, second] : [second, first];
        if (Math.abs(lat) <= 90 && Math.abs(lon) <= 180) exact = nearest(lon, lat);
      }
    }
    let matches = data.places.filter(place => {
      if (phrase) return (place.region || permitted(place.node))
        && [place.name, ...(place.aliases || [])].some(name => normalize(name).includes(phrase));
      return permitted(place.node) && place.category !== "sample" && (scope === "full" || !place.region);
    });
    if (!phrase && scope === "full") {
      matches = [...matches.filter(place => place.region).slice(0, 4), ...matches.filter(place => !place.region)];
    }
    return (exact ? [exact, ...matches] : matches).slice(0, 8);
  }

  function closeLocation(key) {
    const field = fields[key];
    field.input.setAttribute("aria-expanded", "false");
    field.input.removeAttribute("aria-activedescendant");
    field.list.hidden = true;
    field.active = -1;
  }

  function highlightLocation(key) {
    const field = fields[key];
    field.list.querySelectorAll("[role=option]").forEach((item, index) => {
      const active = index === field.active;
      item.classList.toggle("active", active);
      item.setAttribute("aria-selected", String(active));
    });
    if (field.active >= 0) {
      const option = byId(key + "-candidate-" + field.active);
      field.input.setAttribute("aria-activedescendant", option.id);
      option.scrollIntoView({ block: "nearest" });
    } else {
      field.input.removeAttribute("aria-activedescendant");
    }
  }

  function chooseLocation(key, choice) {
    if (!permitted(choice.node)) setScope("full", { refill: false });
    setPoint(key, choice);
    setPicking(null);
    if (points.source && points.target) search(!!choice.region);
  }

  function showLocations(key, query) {
    const field = fields[key];
    field.candidates = suggestions(query);
    field.active = -1;
    field.list.replaceChildren();
    if (field.candidates.length === 0) {
      const note = document.createElement("div");
      note.className = "empty-location";
      note.textContent = "일치하는 장소가 없어요. 지도에서 선택해 보세요.";
      field.list.append(note);
    }
    field.candidates.forEach((choice, index) => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "location-item";
      item.id = key + "-candidate-" + index;
      item.tabIndex = -1;
      item.setAttribute("role", "option");
      item.setAttribute("aria-selected", "false");
      const name = document.createElement("span");
      name.textContent = choice.name;
      const type = document.createElement("small");
      type.textContent = choice.region ? "주변 지역" : (placeTypes[choice.category] || "교내 장소");
      item.append(name, type);
      item.addEventListener("pointerdown", event => event.preventDefault());
      item.addEventListener("click", () => chooseLocation(key, choice));
      field.list.append(item);
    });
    field.list.hidden = false;
    field.input.setAttribute("aria-expanded", "true");
    field.input.removeAttribute("aria-activedescendant");
  }

  function paintEndpoints() {
    map.setEndpoints(points.source?.node ?? null, points.target?.node ?? null);
  }

  function invalidate() {
    report = null;
    map.setRoutes(null, null);
    displayResults();
  }

  function setPoint(key, choice) {
    points[key] = choice;
    fields[key].input.value = choice?.name ?? "";
    closeLocation(key);
    paintEndpoints();
    showMessage();
    invalidate();
  }

  function setPicking(point) {
    picking = point;
    const hint = byId("pick-hint");
    hint.textContent = point ? "지도에서 " + marker[point] + " 선택" : "지도를 눌러 지점 선택";
    hint.classList.toggle("active", !!point);
    host.classList.toggle("picking", !!point);
    for (const button of pickButtons) {
      button.setAttribute("aria-pressed", String(button.dataset.pick === point));
    }
  }

  function pickLocation({lon, lat}) {
    const key = picking || (points.source && !points.target ? "target" : "source");
    const point = nearest(lon, lat);
    if (!point) {
      showMessage("선택한 위치 근처에 보행로가 없어요. 범위를 바꾸거나 길 가까이를 눌러 주세요.");
      return;
    }
    setPoint(key, point);
    setPicking(key === "source" ? "target" : null);
    if (key === "target" && points.source) search(false);
  }

  function setScope(value, { refill = true } = {}) {
    if (scope === value) return;
    scope = value;
    for (const button of scopeButtons) {
      button.setAttribute("aria-pressed", String(button.dataset.scope === scope));
    }
    for (const key of Object.keys(fields)) closeLocation(key);
    map.setScope(scope);
    setPicking(null);
    let removed = false;
    for (const key of Object.keys(fields)) {
      if (points[key] && !permitted(points[key].node)) {
        setPoint(key, null);
        removed = true;
      }
    }
    showMessage(removed ? "교내 밖의 지점을 지웠어요. 교내에서 다시 선택해 주세요." : "");
    if (refill && points.source && points.target) search(false);
  }

  function currentRoute() {
    if (!report) return null;
    return mode === "shortest" ? report.shortest : (report.routes[selected] ?? null);
  }

  function search(fit = true) {
    for (const key of Object.keys(fields)) {
      if (points[key]) continue;
      const query = fields[key].input.value.trim();
      if (!query) continue;
      const matches = suggestions(query);
      const choice = matches.find(item => normalize(item.name) === normalize(query)
        || item.category === "coordinates" || item.category === "node")
        ?? (matches.length === 1 ? matches[0] : null);
      if (choice) {
        if (!permitted(choice.node)) setScope("full", { refill: false });
        setPoint(key, choice);
      }
    }
    if (!points.source || !points.target) {
      showMessage("출발점과 도착점을 먼저 선택해 주세요.");
      return;
    }
    if (points.source.node === points.target.node) {
      showMessage("출발점과 도착점이 같은 길에 연결됐어요. 다른 지점을 선택해 주세요.");
      invalidate();
      return;
    }
    for (const key of Object.keys(fields)) closeLocation(key);
    setPicking(null);
    showMessage();
    report = router.search(points.source.node, points.target.node, scope);
    mode = "pareto";
    const stepFree = report.routes.findIndex(route => route.stairsM === 0);
    selected = stepFree >= 0 ? stepFree : Math.max(0, report.routes.length - 1);
    map.setRoutes(report.shortest, currentRoute(), { fit });
    displayResults();
    if (!report.shortest) showMessage("두 지점 사이에 연결된 경로가 없어요. 지점이나 범위를 바꿔 보세요.");
  }

  function distanceParts(distance) {
    return distance >= 1000 ? [nThree.format(distance / 1000), "km"] : [nWhole.format(distance), "m"];
  }

  function walkingTime(distance) {
    const seconds = Math.round(distance * 0.9);
    if (seconds < 60) return "약 " + nWhole.format(Math.max(1, seconds)) + "초";
    return "약 " + nWhole.format(Math.round(seconds / 60)) + "분";
  }

  function routeTitle(route, index) {
    if (mode === "shortest") return "거리 최단";
    if (index === 0) return "거리 최단";
    if (route.stairsM === 0) return "계단 없는 최단";
    if (index === report.routes.length - 1) return "계단 최소";
    return "절충 경로 " + index;
  }

  function resultCard(route, index) {
    const button = document.createElement("button");
    button.className = "route-card";
    button.type = "button";
    button.dataset.routeIndex = index;
    button.setAttribute("aria-pressed", String(mode === "shortest" || selected === index));
    const icon = document.createElement("span");
    icon.className = "route-icon";
    icon.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-route"></use></svg>';
    const copy = document.createElement("span");
    const title = document.createElement("span");
    title.className = "route-title";
    title.textContent = routeTitle(route, index);
    const meta = document.createElement("span");
    meta.className = "route-secondary";
    const difference = Math.max(0, route.distanceM - report.shortest.distanceM);
    meta.textContent = "계단 " + nOne.format(route.stairsM) + " m · " + walkingTime(route.distanceM)
      + (difference >= .1 ? " · +" + nOne.format(difference) + " m" : "");
    copy.append(title, meta);
    const measure = document.createElement("span");
    measure.className = "route-distance";
    const [length, unitText] = distanceParts(route.distanceM);
    const unit = document.createElement("small");
    unit.textContent = unitText;
    measure.append(length, " ", unit);
    button.append(icon, copy, measure);
    button.addEventListener("click", () => {
      if (mode === "pareto") selected = index;
      for (const card of results.querySelectorAll(".route-card")) {
        card.setAttribute("aria-pressed", String(card === button));
      }
      map.setRoutes(report.shortest, currentRoute());
      displayAnalysis();
    });
    return button;
  }

  function displayAnalysis() {
    if (!report?.shortest) return;
    const route = currentRoute();
    const selectedStats = byId("analysis-data");
    selectedStats.replaceChildren();
    const table = document.createElement("table");
    table.innerHTML = "<thead><tr><th scope='col'>방식</th><th scope='col'>탐색 후보</th><th scope='col'>계산 시간</th></tr></thead>";
    const body = table.createTBody();
    const stats = report.stats;
    for (const [name, expanded, time] of [
      ["거리 최단", stats.shortestExpanded, stats.shortestMs],
      ["다목적", stats.paretoExpanded, stats.paretoMs],
    ]) {
      const row = body.insertRow();
      for (const value of [name, nWhole.format(expanded), nThree.format(time) + " ms"]) {
        row.insertCell().textContent = value;
      }
    }
    const detail = document.createElement("p");
    detail.className = "analysis-detail";
    detail.textContent = "선택 경로 " + nOne.format(route.distanceM) + " m · "
      + nOne.format(route.stairsM) + " m 계단 · " + nWhole.format(route.edges.length) + "개 구간";
    selectedStats.append(table, detail);
  }

  function displayResults() {
    const found = !!report?.shortest;
    for (const id of ["route-tabs", "result-count", "analysis", "result-note"]) byId(id).hidden = !found;
    results.replaceChildren();
    if (!found) {
      const empty = document.createElement("p");
      empty.className = "route-empty";
      empty.textContent = report ? "이 범위에서 비교할 경로가 없어요." : "출발점과 도착점을 선택해 주세요.";
      results.append(empty);
      return;
    }
    for (const button of routeButtons) button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
    byId("result-count").textContent = mode === "pareto" ? nWhole.format(report.routes.length) + "개 대안" : "1개 경로";
    const routes = mode === "pareto" ? report.routes : [report.shortest];
    for (const [index, route] of routes.entries()) results.append(resultCard(route, index));
    displayAnalysis();
  }

  function showExample() {
    setScope("campus", { refill: false });
    if (!data.sample) return;
    for (const key of Object.keys(fields)) {
      const node = data.sample[key];
      const point = data.places.find(place => place.node === node && place.category === "sample");
      setPoint(key, point || { node, name: "예시 " + marker[key], category: "sample" });
    }
    search();
  }

  for (const [key, field] of Object.entries(fields)) {
    field.input.addEventListener("focus", () => showLocations(key, points[key] ? "" : field.input.value));
    field.input.addEventListener("blur", () => closeLocation(key));
    field.input.addEventListener("input", () => {
      points[key] = null;
      paintEndpoints();
      invalidate();
      showMessage();
      showLocations(key, field.input.value);
    });
    field.input.addEventListener("keydown", event => {
      if (event.isComposing) return;
      if (event.key === "Escape") return closeLocation(key);
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        if (field.list.hidden) showLocations(key, field.input.value);
        const end = field.candidates.length - 1;
        field.active = event.key === "ArrowDown"
          ? Math.min(field.active + 1, end)
          : (field.active <= 0 ? end : field.active - 1);
        highlightLocation(key);
      } else if (event.key === "Enter") {
        event.preventDefault();
        if ((!points[key] || field.active >= 0) && field.candidates.length && !field.list.hidden) {
          chooseLocation(key, field.candidates[Math.max(0, field.active)]);
        } else {
          search();
        }
      }
    });
  }
  for (const button of pickButtons) {
    button.addEventListener("click", () => {
      const next = button.dataset.pick;
      setPicking(picking === next ? null : next);
      if (picking && matchMedia("(max-width: 720px)").matches) {
        host.scrollIntoView({ block: "center", behavior: "instant" });
      }
    });
  }
  for (const button of scopeButtons) {
    button.addEventListener("click", () => setScope(button.dataset.scope));
  }
  for (const button of routeButtons) {
    button.addEventListener("click", () => {
      mode = button.dataset.mode;
      map.setRoutes(report.shortest, currentRoute());
      displayResults();
    });
  }
  byId("search").addEventListener("click", () => search());
  byId("example").addEventListener("click", showExample);
  byId("swap").addEventListener("click", () => {
    const source = points.source, target = points.target;
    setPoint("source", target);
    setPoint("target", source);
    setPicking(null);
    if (source && target) search(false);
  });
  byId("zoom-in").addEventListener("click", () => map.zoomBy(1.35));
  byId("zoom-out").addEventListener("click", () => map.zoomBy(1 / 1.35));
  byId("map-fit").addEventListener("click", () => report?.shortest ? map.fitRoutes() : map.resetView());
  byId("about-button").addEventListener("click", () => byId("about").showModal());

  displayResults();
  showExample();
})();
