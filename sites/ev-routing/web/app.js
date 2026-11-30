import { renderBatchChart } from './batch-chart.js';
import { mountQueueSimulation } from './queue-simulation.js';

const $ = (id) => document.getElementById(id);
const form = $('route-form');
const vehicleField = $('vehicle-profile');
const capacityField = $('capacity');
const fields = { origin: $('origin'), destination: $('destination') };
const placeList = { origin: $('origin-suggestions'), destination: $('destination-suggestions') };
const placeKinds = { origin: '출발지', destination: '도착지' };
const selected = { origin: null, destination: null };
const lookups = {};
const routeKinds = {
  fastest: { name: '총시간 최소', color: '#087665' },
  nearest: { name: '가까운 충전소 우선', color: '#524bc0', dashArray: '8 9' },
  dijkstra: { name: '다익스트라', color: '#175a97', model: '누적 소요시간(g)으로 탐색' },
  astar: { name: '표준 A*', color: '#6d3f9b', dashArray: '3 12', weight: 6, model: '누적 소요시간과 남은 예상시간(g + h)으로 탐색' },
  greedy: { name: 'Greedy Best-First', color: '#a13d25', dashArray: '8 9', model: '남은 예상시간(h)만으로 탐색' },
};
const comparisonModes = {
  algorithms: { title: '알고리즘 결과', keys: ['dijkstra', 'astar', 'greedy'] },
  routes: { title: '충전 전략 결과', keys: ['fastest', 'nearest'] },
};
const objectiveTitles = { time: '시간 우선', cost: '충전비 우선' };
const modeButtons = Array.from(document.querySelectorAll('[data-comparison-mode]'));
const resultRegion = $('route-results');
const searchDemoPanel = $('search-demo-panel');
const krNumber = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 1 });
const energyNumber = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 2 });
const wholeNumber = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 0 });
const msNumber = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 3 });
const mapNode = $('map');
let map;
let endpointLayer;
let stationLayer;
let routeLayer;
let stopLayer;
let queueLayer;
let queueRenderer;
let queueSimulation;
let queueMarker;
let queueGeometry;
let queueVehicle = false;
let routeRenderer;
let stopRenderer;
let demo;
let vehicleProfiles;
let customCapacity = 60;
let ready = false;
let stations = [];
const chargerMarkers = new Map();
let seed = 1;
let waits = {};
let networkWaits = null;
let waitLoadFailed = false;
let waitsAbort;
let routeAbort;
let batchAbort;
let fallbackTariff;
let comparisonMode = 'algorithms';
let visibleMode = 'algorithms';
let searchDemo;
let comparison = null;
let routeObjective = 'time';
let batchObjective = 'time';
let batchComparison = null;
let activePopup = null;
let picking = '';

function element(tag, klass, content) {
  const node = document.createElement(tag);
  if (klass) node.className = klass;
  if (content !== undefined) node.textContent = content;
  return node;
}

function pointIsValid(point) {
  return point && Number.isFinite(point.lat) && Number.isFinite(point.lon)
    && Math.abs(point.lat) <= 90 && Math.abs(point.lon) <= 180;
}

function parsePoint(text) {
  const match = text.match(/^\s*(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)\s*$/);
  if (!match) return null;
  const point = { lat: Number(match[1]), lon: Number(match[2]), label: text.trim() };
  return pointIsValid(point) ? point : null;
}

async function request(path, options) {
  const response = await fetch(path, options);
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) throw new Error(data?.error || '서버 응답을 확인할 수 없습니다.');
  return data;
}

async function fillMissingChargingCosts(data, routes) {
  const missing = routes.filter((route) => route.available && !Number.isFinite(route.totalCostWon));
  for (const route of missing) {
    if (!route.stop) route.totalCostWon = 0;
  }
  const chargingRoutes = missing.filter((route) => route.stop);
  if (!chargingRoutes.length) return;

  // Older servers provide charging energy and station IDs without pricing fields.
  fallbackTariff ??= request('/charging-tariff.json').catch(() => {
    fallbackTariff = undefined;
    return null;
  });
  const tariff = await fallbackTariff;
  if (!Array.isArray(tariff?.tiers)) return;
  data.tariff ??= tariff;
  const stationPowers = new Map(stations.map(({ id, powerKw }) => [id, powerKw]));
  for (const route of chargingRoutes) {
    const stop = route.stop;
    const ratedPower = stop.powerKw ?? stationPowers.get(stop.stationId);
    if (!Number.isFinite(ratedPower) || ratedPower <= 0 || !Number.isFinite(stop.energyKwh)) continue;
    const tier = tariff.tiers.find(({ ratedKwBelow }) => ratedKwBelow === null || ratedPower < ratedKwBelow);
    if (!Number.isFinite(tier?.tenthsOfWonPerKwh)) continue;
    stop.priceWonPerKwh = tier.tenthsOfWonPerKwh / 10;
    route.totalCostWon = stop.energyKwh * stop.priceWonPerKwh;
  }
}

function status(message = '', tone = '', id = 'form-message') {
  const node = $(id);
  node.hidden = !message;
  node.textContent = message;
  node.dataset.tone = tone;
}

function timeLabel(seconds) {
  if (seconds === null || !Number.isFinite(Number(seconds))) return '—';
  const value = Math.max(0, Math.round(Number(seconds)));
  if (value > 0 && value < 60) return `${value}초`;
  const minutes = Math.round(value / 60);
  const hours = Math.floor(minutes / 60);
  return hours ? `${hours}시간 ${minutes % 60}분` : `${minutes}분`;
}

function preciseTimeLabel(seconds) {
  const value = Math.max(0, Math.round(seconds));
  const hours = Math.floor(value / 3600);
  const minutes = Math.floor(value / 60) % 60;
  const parts = [];
  if (hours) parts.push(`${hours}시간`);
  if (minutes || hours) parts.push(`${minutes}분`);
  parts.push(`${value % 60}초`);
  return parts.join(' ');
}

function numberLabel(value, unit, formatter = krNumber) {
  if (value === null || !Number.isFinite(Number(value))) return '—';
  return `${formatter.format(Number(value))}${unit}`;
}

function renderPriceBasis(id, tariff, hasPrices) {
  const note = $(id);
  note.hidden = !tariff || !hasPrices;
  if (note.hidden) return;
  const source = element('a', '', tariff.paymentProfile);
  source.href = tariff.sourceUrl;
  source.target = '_blank';
  source.rel = 'noreferrer';
  const date = tariff.asOf ? ` (${tariff.asOf})` : '';
  note.replaceChildren('예상 충전비는 ', source, `${date} 기준입니다.`);
}

function initMap() {
  if (typeof L === 'undefined') {
    const node = $('map-message');
    node.textContent = '지도 구성요소를 불러오지 못했습니다.';
    node.hidden = false;
    $('station-toggle').disabled = true;
    $('fit-button').disabled = true;
    Object.keys(fields).forEach((kind) => { $(`pick-${kind}`).disabled = true; });
    return;
  }
  map = L.map(mapNode, { zoomControl: false, preferCanvas: true, minZoom: 5, maxZoom: 19 })
    .setView([36.35, 127.83], 7);
  map.attributionControl.setPrefix(false);
  L.control.zoom({ position: 'bottomright', zoomInTitle: '확대', zoomOutTitle: '축소' }).addTo(map);
  const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    maxZoom: 19,
  }).addTo(map);
  const tileMessage = $('map-message');
  let hasTiles = false;
  tiles.on('tileload', () => {
    hasTiles = true;
    tileMessage.hidden = true;
  });
  tiles.on('tileerror', () => {
    if (hasTiles) return;
    tileMessage.textContent = '배경 지도를 불러올 수 없어 격자로 표시합니다.';
    tileMessage.hidden = false;
  });
  map.createPane('chargerPane').style.zIndex = '420';
  map.createPane('routesPane').style.zIndex = '450';
  map.createPane('stopPane').style.zIndex = '480';
  map.createPane('queuePane').style.zIndex = '490';
  map.createPane('vehiclePane').style.zIndex = '640';
  routeRenderer = L.svg({ pane: 'routesPane' });
  stopRenderer = L.svg({ pane: 'stopPane' });
  queueRenderer = L.svg({ pane: 'queuePane' });
  stationLayer = L.layerGroup().addTo(map);
  routeLayer = L.layerGroup().addTo(map);
  stopLayer = L.layerGroup().addTo(map);
  queueLayer = L.layerGroup().addTo(map);
  endpointLayer = L.layerGroup().addTo(map);
  map.on('click', (event) => chooseMapPoint(event.latlng));
  new ResizeObserver(() => map.invalidateSize({ pan: false })).observe(mapNode);
}

function drawQueueSimulation(point, geometry, { vehicle = false, follow = false, revised = Boolean(geometry) } = {}) {
  if (!queueLayer) return;
  const layer = { pane: 'queuePane', renderer: queueRenderer };
  if (!point || geometry !== queueGeometry || vehicle !== queueVehicle) {
    queueLayer.clearLayers();
    queueMarker = undefined;
    queueGeometry = geometry;
    queueVehicle = vehicle;
    $('queue-map-legend').hidden = !point;
    $('queue-map-revision').hidden = !(geometry?.length > 1);
    if (geometry?.length > 1) {
      $('queue-map-path-label').textContent = revised ? '재탐색 경로' : '주행 중인 계획';
      L.polyline(geometry, { ...layer, color: '#fff', opacity: .94, weight: 9, interactive: false }).addTo(queueLayer);
      L.polyline(geometry, { ...layer, color: '#a34911', weight: 5, dashArray: '7 6', interactive: false, className: 'queue-active-path' }).addTo(queueLayer);
    }
  }
  if (!point) return;
  const position = [point.lat, point.lon];
  if (queueMarker) {
    queueMarker.setLatLng(position);
  } else if (vehicle) {
    const icon = L.divIcon({ className: 'queue-vehicle-icon', html: '<span aria-hidden="true">🚘</span>', iconSize: [34, 34], iconAnchor: [17, 17] });
    queueMarker = L.marker(position, { pane: 'vehiclePane', icon, keyboard: false, interactive: false, title: '모의 차량' }).addTo(queueLayer);
  } else {
    queueMarker = L.circleMarker(position, { ...layer, color: '#a34911', fillColor: '#fff', fillOpacity: 1, radius: 7, weight: 4 })
      .bindTooltip('모의 현재 위치').addTo(queueLayer);
  }
  if (follow) map.panInside(position, { padding: [42, 42], animate: false });
}

function showQueueMapStatus(message) {
  if (!map) return;
  const hud = $('queue-map-live');
  const text = $('queue-map-live-text');
  hud.hidden = !message;
  if (text.textContent !== message) text.textContent = message;
}

function showNetworkWaits(snapshot, label) {
  networkWaits = snapshot ? { ...snapshot, label } : null;
  $('queue-map-network-time').textContent = snapshot ? `대기 기준 · ${label}` : '';
  $('queue-map-wait-key').hidden = !snapshot;
  for (const [stationId, marker] of chargerMarkers) {
    const hasWait = snapshot?.waits[stationId] > 0;
    marker.setStyle({ color: hasWait ? '#98561b' : '#087665', fillColor: hasWait ? '#fff1cf' : '#f0fff8' });
  }
  refreshOpenPopup();
}

function showQueueMap(point, geometry) {
  const position = [point.lat, point.lon];
  if (geometry?.length > 1) {
    map.fitBounds(L.latLngBounds([position, ...geometry]), { padding: [35, 35], maxZoom: 14 });
  } else {
    map.setView(position, 15);
  }
  mapNode.scrollIntoView({ block: 'center' });
}

function fitJourney() {
  if (!map) return;
  const points = Object.values(selected).filter(pointIsValid).map(({ lat, lon }) => [lat, lon]);
  const geometry = currentRoutes().flatMap((route) => route.available && Array.isArray(route.geometry) ? route.geometry : []);
  if (geometry.length || points.length > 1) {
    map.fitBounds(L.latLngBounds(geometry.length ? geometry.concat(points) : points), { padding: [45, 45], maxZoom: 13 });
  } else if (points.length === 1) {
    map.setView(points[0], 12);
  } else {
    map.setView([36.35, 127.83], 7);
  }
}

function redrawEndpoints() {
  if (!endpointLayer) return;
  endpointLayer.clearLayers();
  for (const [kind, point] of Object.entries(selected)) {
    if (!pointIsValid(point)) continue;
    const icon = L.divIcon({
      html: `<div class="map-pin ${kind}"><span>${kind === 'origin' ? '출' : '도'}</span></div>`,
      iconSize: [30, 30], iconAnchor: [15, 28], tooltipAnchor: [0, -27],
    });
    const marker = L.marker([point.lat, point.lon], { icon, title: `${placeKinds[kind]} ${point.label || ''}` });
    marker.on('click', () => chooseMapPoint(marker.getLatLng()));
    marker.addTo(endpointLayer);
  }
}

function applyPick(next) {
  if (!map) return;
  picking = next;
  mapNode.classList.toggle('picking', Boolean(next));
  $('map-callout').hidden = !next;
  if (next) $('map-callout-text').textContent = `지도를 눌러 ${placeKinds[next]}를 선택하세요.`;
  for (const kind of Object.keys(fields)) $(`pick-${kind}`).setAttribute('aria-pressed', String(kind === next));
}

function chooseMapPoint(location) {
  if (!picking) return;
  const kind = picking;
  const lat = Number(location.lat.toFixed(6));
  const lon = Number(location.lng.toFixed(6));
  if (!pointIsValid({ lat, lon })) return;
  applyPick('');
  selectPlace(kind, { lat, lon, label: `${lat}, ${lon}` });
  fields[kind].focus({ preventScroll: true });
}

function stationPopup(station) {
  const node = element('div', 'charger-popup');
  node.append(element('strong', '', station.name));
  if (station.address) node.append(element('p', 'popup-address', station.address));
  node.append(element('p', 'popup-power', `충전기 최대 ${numberLabel(station.powerKw, ' kW')}`));
  const wait = (networkWaits?.waits ?? waits)[station.id];
  const waitLabel = wait === undefined ? (waitLoadFailed ? '불러오지 못함' : '계산 중') : timeLabel(wait);
  const when = networkWaits?.label ?? `시드 ${seed}`;
  node.append(element('p', 'popup-wait', `${when} · 대기 ${waitLabel}`));
  return node;
}

function plotStations() {
  if (!stationLayer) return;
  stationLayer.clearLayers();
  chargerMarkers.clear();
  for (const station of stations.filter(pointIsValid)) {
    const marker = L.circleMarker([station.lat, station.lon], {
      pane: 'chargerPane', radius: 4.3, weight: 1.75, fillOpacity: 1,
      color: '#087665', fillColor: '#f0fff8', bubblingMouseEvents: false,
    });
    marker.on('click', (event) => {
      if (picking) {
        chooseMapPoint(event.latlng);
        return;
      }
      const content = () => stationPopup(station);
      const popup = L.popup().setLatLng(marker.getLatLng()).setContent(content()).openOn(map);
      activePopup = { content, popup };
    });
    chargerMarkers.set(station.id, marker);
    marker.addTo(stationLayer);
  }
}

function refreshOpenPopup() {
  if (activePopup?.popup.isOpen()) activePopup.popup.setContent(activePopup.content());
}

function showWaits() {
  waitsAbort?.abort();
  const controller = new AbortController();
  waitsAbort = controller;
  waits = {};
  waitLoadFailed = false;
  refreshOpenPopup();
  request(`/api/waits?seed=${encodeURIComponent(seed)}`, { signal: controller.signal }).then((data) => {
    if (waitsAbort !== controller) return;
    waits = data.waits || {};
    refreshOpenPopup();
  }).catch((error) => {
    if (error.name === 'AbortError' || waitsAbort !== controller) return;
    waitLoadFailed = true;
    refreshOpenPopup();
  });
}

function checkedSeed(next) {
  seed = Number(next);
  const input = Array.from($('seed-options').querySelectorAll('input')).find((node) => Number(node.value) === seed);
  if (input) input.checked = true;
  showWaits();
}

function populateSeeds(seeds) {
  for (const value of seeds) {
    const label = element('label', 'seed');
    const input = element('input');
    input.type = 'radio';
    input.name = 'wait-seed';
    input.value = value;
    input.setAttribute('aria-label', `시드 ${value}`);
    input.addEventListener('change', () => {
      checkedSeed(value);
      invalidateComparison();
    });
    label.append(input, element('span', '', String(value).padStart(2, '0')));
    $('seed-options').append(label);
  }
}

function hidePlaces(kind) {
  const input = fields[kind];
  placeList[kind].hidden = true;
  input.setAttribute('aria-expanded', 'false');
  input.removeAttribute('aria-activedescendant');
  if (lookups[kind]) lookups[kind].index = -1;
}

function selectPlace(kind, place) {
  selected[kind] = place;
  fields[kind].value = place.label || `${place.lat}, ${place.lon}`;
  lookups[kind]?.controller?.abort();
  clearTimeout(lookups[kind]?.timer);
  hidePlaces(kind);
  fields[kind].setCustomValidity('');
  redrawEndpoints();
  invalidateTrip();
}

function listSuggestions(kind, places) {
  const lookup = lookups[kind];
  const list = placeList[kind];
  lookup.places = places;
  lookup.index = -1;
  list.replaceChildren();
  if (places.length === 0) list.append(element('p', 'suggestion-message', '결과가 없습니다. 좌표를 입력하거나 지도에서 선택하세요.'));
  places.forEach((place, index) => {
    const button = element('button', '', place.label);
    button.type = 'button';
    button.tabIndex = -1;
    button.id = `${kind}-place-${index}`;
    button.setAttribute('role', 'option');
    button.setAttribute('aria-selected', 'false');
    if (place.detail) button.append(element('span', 'suggestion-detail', place.detail));
    button.addEventListener('click', () => selectPlace(kind, place));
    list.append(button);
  });
  list.hidden = false;
  fields[kind].setAttribute('aria-expanded', 'true');
}

function searchPlaces(kind, query) {
  const lookup = lookups[kind];
  const controller = new AbortController();
  lookup.controller = controller;
  request(`/api/places?q=${encodeURIComponent(query)}`, { signal: controller.signal }).then((data) => {
    if (fields[kind].value.trim() !== query || document.activeElement !== fields[kind]) return;
    listSuggestions(kind, (data.places || []).filter(pointIsValid));
  }).catch((error) => {
    if (error.name !== 'AbortError' && fields[kind].value.trim() === query && document.activeElement === fields[kind]) {
      listSuggestions(kind, []);
    }
  });
}

function attachSearch(kind, input) {
  const lookup = { timer: 0, controller: null, places: [], index: -1 };
  lookups[kind] = lookup;
  input.addEventListener('input', () => {
    input.setCustomValidity('');
    hidePlaces(kind);
    clearTimeout(lookup.timer);
    lookup.controller?.abort();
    const query = input.value.trim();
    selected[kind] = parsePoint(query);
    redrawEndpoints();
    invalidateTrip();
    if (!selected[kind] && query.length >= 2) lookup.timer = setTimeout(() => searchPlaces(kind, query), 200);
  });
  input.addEventListener('keydown', (event) => {
    const choices = lookup.places;
    if (event.key === 'Escape' || event.key === 'Tab') {
      lookup.controller?.abort();
      clearTimeout(lookup.timer);
      hidePlaces(kind);
      return;
    }
    if (event.key === 'Enter' && !selected[kind] && placeList[kind].hidden && input.value.trim().length >= 2) {
      event.preventDefault();
      clearTimeout(lookup.timer);
      lookup.controller?.abort();
      searchPlaces(kind, input.value.trim());
      return;
    }
    if (placeList[kind].hidden || choices.length === 0) return;
    if (event.key === 'Enter') {
      event.preventDefault();
      selectPlace(kind, choices[Math.max(lookup.index, 0)]);
      return;
    }
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
    event.preventDefault();
    const direction = event.key === 'ArrowDown' ? 1 : -1;
    lookup.index = lookup.index < 0 ? (direction > 0 ? 0 : choices.length - 1)
      : (lookup.index + direction + choices.length) % choices.length;
    const options = Array.from(placeList[kind].querySelectorAll('[role="option"]'));
    options.forEach((option, index) => option.setAttribute('aria-selected', String(index === lookup.index)));
    input.setAttribute('aria-activedescendant', options[lookup.index].id);
    options[lookup.index].scrollIntoView({ block: 'nearest' });
  });
}

function updateActions() {
  const disabled = Boolean(routeAbort || batchAbort || !ready);
  for (const [id, pending, label] of [
    ['compare-button', routeAbort, '경로 비교'], ['batch-button', batchAbort, '시드 10개 비교'],
  ]) {
    const button = $(id);
    button.setAttribute('aria-busy', String(Boolean(pending)));
    button.disabled = disabled;
    button.lastElementChild.textContent = pending ? '계산 중' : label;
  }
}

function invalidateComparison() {
  if (routeAbort) {
    routeAbort.abort();
    routeAbort = null;
    updateActions();
  }
  if (comparison) {
    comparison = null;
    queueSimulation.update(null);
    renderComparison();
  }
  status();
}

function invalidateTrip() {
  invalidateComparison();
  batchAbort?.abort();
  batchAbort = null;
  batchComparison = null;
  $('seed-comparison').hidden = true;
  $('batch-summary').replaceChildren();
  $('batch-chart').replaceChildren();
  $('batch-results').replaceChildren();
  status('', '', 'batch-message');
  updateActions();
}

function applyVehicleProfile() {
  const profile = vehicleProfiles?.[vehicleField.value];
  if (!profile) return;
  if (!capacityField.readOnly) customCapacity = capacityField.value;
  capacityField.readOnly = profile.batteryKwh !== null;
  capacityField.value = profile.batteryKwh ?? customCapacity;
  const efficiency = numberLabel(profile.efficiencyKmPerKwh, ' km/kWh');
  const power = numberLabel(profile.chargingPowerKw, ' kW');
  $('vehicle-hint').textContent = vehicleField.value === 'ray-ev'
    ? `복합 전비 ${efficiency} · 급속 충전 평균 약 ${power} 적용`
    : `전비 ${efficiency} · 차량 충전 상한 ${power}`;
  invalidateTrip();
}

function currentRoutes() {
  if (comparisonMode === 'algorithms') return routesForObjective(comparison?.data, routeObjective);
  const routes = comparison?.data[comparisonMode];
  return Array.isArray(routes) ? routes : [];
}

function hasAlgorithmResults(algorithms) {
  return Array.isArray(algorithms) &&
    comparisonModes.algorithms.keys.every((key) => algorithms.some((route) => route?.key === key));
}

function routesForObjective(data, objective) {
  return objective === 'cost' && hasAlgorithmResults(data?.costAlgorithms)
    ? data.costAlgorithms : data?.algorithms || [];
}

function renderObjectiveSwitch(id, objective, hasCostPlans) {
  const group = $(id);
  group.hidden = !hasCostPlans;
  for (const button of group.querySelectorAll('[data-objective]')) {
    button.setAttribute('aria-pressed', String(button.dataset.objective === (hasCostPlans ? objective : 'time')));
  }
}

function bindObjectiveSwitch(id, onSelect) {
  $(id).addEventListener('click', (event) => {
    const objective = event.target.closest('[data-objective]')?.dataset.objective;
    if (objective) onSelect(objective);
  });
}

function drawPaths(routes) {
  if (!routeLayer) return;
  routeLayer.clearLayers();
  stopLayer.clearLayers();
  const stops = new Map();
  for (const key of comparisonModes[comparisonMode].keys) {
    const route = routes.find((item) => item.key === key);
    if (!route?.available || !Array.isArray(route.geometry) || route.geometry.length < 2) continue;
    const { color, dashArray, weight = dashArray ? 4.5 : 8 } = routeKinds[key];
    if (!dashArray) L.polyline(route.geometry, { pane: 'routesPane', renderer: routeRenderer, color: '#fff', opacity: .9, weight: 11, interactive: false }).addTo(routeLayer);
    L.polyline(route.geometry, {
      pane: 'routesPane', renderer: routeRenderer, color, weight, opacity: .96, dashArray, interactive: false,
    }).addTo(routeLayer);
    if (pointIsValid(route.stop)) {
      const id = route.stop.stationId || `${route.stop.lat},${route.stop.lon}`;
      if (!stops.has(id)) stops.set(id, []);
      stops.get(id).push({ key, stop: route.stop });
    }
  }
  for (const entries of stops.values()) {
    const { key, stop } = entries[0];
    const content = () => {
      const details = element('div', 'charger-popup');
      details.append(element('strong', '', stop.name));
      if (networkWaits) {
        details.append(element('p', 'popup-wait', `현재 모의 대기 ${timeLabel(networkWaits.waits[stop.stationId])}`));
      }
      for (const entry of entries) {
        const label = networkWaits ? '출발 계획의 대기' : '대기';
        details.append(element('p', 'popup-wait', `${routeKinds[entry.key].name} · ${numberLabel(entry.stop.energyKwh, ' kWh', energyNumber)} 충전 · ${label} ${timeLabel(entry.stop.waitSeconds)}`));
      }
      return details;
    };
    L.circleMarker([stop.lat, stop.lon], {
      pane: 'stopPane', renderer: stopRenderer, color: routeKinds[key].color,
      fillColor: '#fff', fillOpacity: 1, weight: 3.5, radius: 9,
    }).bindPopup(content).on('popupopen', ({ popup }) => { activePopup = { content, popup }; }).addTo(stopLayer);
  }
}

function appendSearchMetrics(card, route, heading) {
  const metrics = element('dl', 'result-search');
  for (const [label, value, format] of [
    ['탐색한 상태', route.expandedStates, (count) => `${wholeNumber.format(count)}개`],
    ['탐색 시간', route.searchMs, (ms) => `${msNumber.format(ms)} ms`],
  ]) {
    if (!Number.isFinite(value) || value < 0) continue;
    const group = element('div');
    group.append(element('dt', '', label), element('dd', '', format(value)));
    metrics.append(group);
  }
  if (metrics.childElementCount) {
    if (heading) card.append(element('p', 'result-search-label', heading));
    card.append(metrics);
  }
}

function sameRoutePlan(first, second) {
  if (!first?.available || !second?.available) return false;
  const routeFields = ['totalSeconds', 'totalCostWon', 'distanceMeters', 'arrivalSocPercent', 'driveSeconds', 'waitSeconds', 'chargeSeconds'];
  if (routeFields.some((field) => first[field] !== second[field]) || Boolean(first.stop) !== Boolean(second.stop)) return false;
  const stopFields = ['stationId', 'chargerId', 'powerKw', 'effectivePowerKw', 'energyKwh', 'arrivalSocPercent', 'departureSocPercent', 'priceWonPerKwh'];
  if (first.stop && stopFields.some((field) => first.stop[field] !== second.stop[field])) return false;
  if (first.geometry?.length !== second.geometry?.length) return false;
  return first.geometry?.every(([lat, lon], index) => lat === second.geometry[index][0] && lon === second.geometry[index][1]) ?? true;
}

function appendRoutePlan(card, route, showPrice, { searchMetrics = true } = {}) {
  if (!route?.available) {
    const message = comparison ? '이 조건으로 도달 가능한 경로를 찾지 못했습니다.' : '경로 비교를 실행하면 결과가 표시됩니다.';
    card.append(element('p', 'empty-result', route?.message || message));
    if (route && searchMetrics) appendSearchMetrics(card, route);
    return;
  }
  if (showPrice) {
    const overview = element('dl', 'result-overview');
    const time = element('div');
    time.append(element('dt', '', '총 소요시간'), element('dd', 'result-total', preciseTimeLabel(route.totalSeconds)));
    const cost = element('div');
    const price = Number.isFinite(route.totalCostWon) ? numberLabel(route.totalCostWon, '원', wholeNumber) : '확인 불가';
    cost.append(element('dt', '', '예상 충전비'), element('dd', 'result-price', price));
    overview.append(time, cost);
    card.append(overview);
  } else {
    card.append(element('p', 'result-total', timeLabel(route.totalSeconds)));
  }
  const distance = numberLabel(Number(route.distanceMeters) / 1000, ' km');
  card.append(element('p', 'result-detail', `${distance} · 도착 잔량 ${numberLabel(route.arrivalSocPercent, '%')}`));
  const strip = element('div', 'time-strip');
  strip.setAttribute('aria-hidden', 'true');
  const times = element('dl', 'result-times');
  for (const [name, style, value] of [
    ['주행', 'drive', route.driveSeconds], ['대기', 'wait', route.waitSeconds], ['충전', 'charge', route.chargeSeconds],
  ]) {
    if (Number(value) > 0) {
      const part = element('span', `time-${style}`);
      part.style.flexGrow = String(Number(value));
      strip.append(part);
    }
    const group = element('div');
    group.append(element('dt', '', name), element('dd', '', timeLabel(value)));
    times.append(group);
  }
  card.append(strip, times);
  const details = element('div', 'result-stop');
  if (route.stop) {
    const stop = route.stop;
    const appliedPower = Number.isFinite(stop.effectivePowerKw) && stop.effectivePowerKw !== stop.powerKw
      ? ` · 적용 ${numberLabel(stop.effectivePowerKw, ' kW')}` : '';
    const stopLabel = showPrice ? `${stop.name} · 1회 충전` : stop.name;
    details.append(element('strong', '', stopLabel), element('p', '', `정격 ${numberLabel(stop.powerKw, ' kW')}${appliedPower} · ${numberLabel(stop.energyKwh, ' kWh', energyNumber)} 충전`));
    details.append(element('p', '', `충전소 도착 ${numberLabel(stop.arrivalSocPercent, '%')} · 출발 ${numberLabel(stop.departureSocPercent, '%')}`));
    if (showPrice && Number.isFinite(stop.priceWonPerKwh)) {
      const unitPrice = stop.priceWonPerKwh === 0 ? '무료 충전' : `충전 단가 ${numberLabel(stop.priceWonPerKwh, '원/kWh')}`;
      details.append(element('p', '', unitPrice));
    }
  } else {
    details.append(element('strong', '', '충전 없이 도착'));
  }
  card.append(details);
  if (searchMetrics) appendSearchMetrics(card, route);
}

function renderResult(key, route, costRoute) {
  const card = element('article', `panel result-card ${key}`);
  const { name, model } = routeKinds[key];
  const title = element('div', 'result-title');
  title.append(element('i', `key-route key-${key}`), element('h3', '', name));
  card.append(title);
  if (model) card.append(element('p', 'result-model', costRoute ? `시간 우선에서 ${model}` : model));
  if (!costRoute) {
    appendRoutePlan(card, route, comparisonMode === 'algorithms');
    return card;
  }

  if (sameRoutePlan(route, costRoute)) {
    const plan = renderObjectiveHeading('시간·충전비 공통 계획', true);
    appendRoutePlan(plan, route, true, { searchMetrics: false });
    appendSearchMetrics(plan, route, `${objectiveTitles.time} 탐색`);
    appendSearchMetrics(plan, costRoute, `${objectiveTitles.cost} 탐색`);
    card.append(plan);
    return card;
  }

  for (const [objective, option] of [['time', route], ['cost', costRoute]]) {
    const plan = renderObjectiveHeading(objectiveTitles[objective], objective === routeObjective);
    plan.dataset.objective = objective;
    appendRoutePlan(plan, option, true);
    card.append(plan);
  }
  return card;
}

function renderObjectiveHeading(label, active) {
  const plan = element('section', 'result-objective');
  const heading = element('div', 'result-objective-heading');
  heading.append(element('h4', '', label));
  if (active) heading.append(element('span', 'result-map-active', '지도 표시'));
  plan.append(heading);
  return plan;
}

function renderComparison() {
  const routes = currentRoutes();
  const data = comparison?.data;
  const hasCostPlans = comparisonMode === 'algorithms' && hasAlgorithmResults(data?.costAlgorithms);
  const timeRoutes = hasCostPlans ? data.algorithms : routes;
  const costRoutes = hasCostPlans ? data.costAlgorithms : [];
  const cards = comparisonModes[comparisonMode].keys.map((key) =>
    renderResult(key, timeRoutes.find((route) => route.key === key), costRoutes.find((route) => route.key === key)));
  renderObjectiveSwitch('map-objective-switch', routeObjective, hasCostPlans);
  $('map-title').textContent = hasCostPlans ? `경로 지도 · ${objectiveTitles[routeObjective]}` : '경로 지도';
  resultRegion.dataset.mode = comparisonMode;
  resultRegion.replaceChildren(...cards);
  $('comparison-seed').hidden = !comparison;
  if (data) {
    const candidateCount = Number.isInteger(data.candidateCount) ? ` · 후보 ${wholeNumber.format(data.candidateCount)}곳` : '';
    const { name } = vehicleProfiles[comparison.trip.vehicleProfile];
    $('comparison-seed').textContent = `${name} · 대기 시나리오 ${comparison.scenario}${candidateCount}`;
  }
  $('comparison-note').hidden = !data?.searchLimited;
  if (data?.searchLimited) $('comparison-note').textContent = '탐색 한도에 도달해 현재 탐색 범위의 결과를 표시합니다.';
  renderPriceBasis('comparison-pricing', data?.tariff,
    comparisonMode === 'algorithms' && [...timeRoutes, ...costRoutes].some((route) => route.available && Number.isFinite(route.totalCostWon)));
  drawPaths(routes);
}

async function showSearchDemo() {
  try {
    if (!searchDemo) {
      const { initSearchDemo } = await import('./search-demo.js');
      searchDemo ??= initSearchDemo(searchDemoPanel);
    }
    if (visibleMode === 'demo') await searchDemo.show();
  } catch {
    searchDemo = undefined;
    const message = element('p', 'form-message', '탐색 시연 화면을 불러오지 못했습니다.');
    message.setAttribute('role', 'status');
    searchDemoPanel.replaceChildren(message);
  }
}

function selectComparisonMode(mode) {
  if (mode === visibleMode) return;
  if (visibleMode === 'demo') searchDemo?.hide();
  visibleMode = mode;
  const showingDemo = mode === 'demo';
  $('page-heading-title').textContent = showingDemo ? '알고리즘 탐색 시연' : '충전 경로 비교';
  $('page-heading-description').textContent = showingDemo
    ? '출발점에서 이어지는 도로와 충전소를 따라 계산 과정을 확인합니다.'
    : '같은 여정과 대기시간 시드에서 경로와 충전 계획을 비교합니다.';
  for (const button of modeButtons) button.setAttribute('aria-pressed', String(button.dataset.comparisonMode === mode));
  $('route-comparison-panel').hidden = showingDemo;
  $('route-footer').hidden = showingDemo;
  searchDemoPanel.hidden = !showingDemo;
  $('search-demo-footer').hidden = !showingDemo;
  if (showingDemo) {
    queueSimulation.update(null);
    applyPick('');
    showSearchDemo();
    return;
  }
  comparisonMode = mode;
  queueSimulation.update(mode === 'algorithms' ? comparison : null);
  const { title, keys } = comparisonModes[mode];
  $('comparison-title').textContent = title;
  $('comparison-model').hidden = mode !== 'algorithms';
  const legend = keys.map((key) => {
    const item = element('span');
    item.append(element('i', `key-route key-${key}`), routeKinds[key].name);
    return item;
  });
  const station = element('span');
  station.append(element('i', 'key-charger'), '충전소');
  $('map-legend').replaceChildren(...legend, station);
  map?.invalidateSize();
  renderComparison();
  if (comparison) fitJourney();
}

function readTrip(messageId = 'form-message') {
  for (const kind of Object.keys(fields)) {
    selected[kind] ||= parsePoint(fields[kind].value);
    if (!pointIsValid(selected[kind])) {
      status(`${placeKinds[kind]}를 검색 결과나 지도에서 선택하거나 좌표로 입력하세요.`, 'error', messageId);
      fields[kind].focus();
      return null;
    }
    hidePlaces(kind);
  }
  redrawEndpoints();
  applyPick('');
  return {
    ...selected, vehicleProfile: vehicleField.value,
    batteryKwh: capacityField.valueAsNumber, socPercent: $('soc').valueAsNumber,
  };
}

async function compare(event) {
  event.preventDefault();
  if (routeAbort || batchAbort || !ready) return;
  const trip = readTrip();
  if (!trip) return;
  const scenario = seed;
  const controller = new AbortController();
  routeAbort = controller;
  updateActions();
  status('같은 조건으로 경로와 충전 계획을 계산하고 있습니다.');
  try {
    const data = await request('/api/route', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: controller.signal,
      body: JSON.stringify({ ...trip, seed: scenario }),
    });
    if (routeAbort !== controller) return;
    if (!hasAlgorithmResults(data.algorithms)) throw new Error('세 알고리즘의 결과를 확인할 수 없습니다.');
    await fillMissingChargingCosts(data, [...data.algorithms, ...(data.costAlgorithms || [])]);
    if (routeAbort !== controller) return;
    comparison = { data, scenario, trip };
    queueSimulation.update(comparisonMode === 'algorithms' ? comparison : null);
    renderComparison();
    fitJourney();
    status();
  } catch (error) {
    if (routeAbort === controller && error.name !== 'AbortError') status(error.message, 'error');
  } finally {
    if (routeAbort === controller) {
      routeAbort = null;
      updateActions();
    }
  }
}

function appendBatchRoute(cell, result) {
  if (!result?.available) {
    cell.append(element('span', 'batch-station', '경로 없음'));
    if (result?.message) cell.title = result.message;
    return;
  }
  cell.append(element('strong', 'batch-station', result.stop?.name || '충전 없이 도착'));
  const metrics = element('div', 'batch-metrics');
  metrics.append(
    element('span', '', `${numberLabel(result.stop?.energyKwh ?? 0, ' kWh', energyNumber)} 충전`),
    element('span', 'batch-total', `총 ${preciseTimeLabel(result.totalSeconds)}`),
  );
  if (Number.isFinite(result.totalCostWon)) {
    const price = result.stop?.priceWonPerKwh === 0 ? '무료 충전' : `예상 ${numberLabel(result.totalCostWon, '원', wholeNumber)}`;
    metrics.append(element('span', 'batch-price', price));
  }
  cell.append(metrics);
}

function batchCell(key, route, costRoute) {
  const cell = element('td');
  cell.dataset.algorithm = key;
  if (!costRoute) {
    appendBatchRoute(cell, route);
    return cell;
  }
  if (sameRoutePlan(route, costRoute)) {
    cell.append(element('span', 'batch-objective-label', '두 기준 동일'));
    appendBatchRoute(cell, route);
    return cell;
  }
  for (const [objective, option] of [['time', route], ['cost', costRoute]]) {
    const group = element('div', 'batch-route-objective');
    group.append(element('span', 'batch-objective-label', objectiveTitles[objective]));
    appendBatchRoute(group, option);
    cell.append(group);
  }
  return cell;
}

function summarizeSeedBatch(results, objective) {
  const keys = comparisonModes.algorithms.keys;
  const averages = Object.fromEntries(keys.map((key) => [key, { count: 0, sum: 0, priceCount: 0, priceSum: 0 }]));
  let maxGap = -1;
  let maxSeeds = [];
  let comparableValues = 0;
  let comparableStops = 0;
  let differentStops = 0;

  for (const { seed: scenario, algorithms } of results) {
    const routes = keys.map((key) => algorithms.find((result) => result.key === key));
    const times = routes.map((route) => route?.available && Number.isFinite(route.totalSeconds) && route.totalSeconds >= 0
      ? route.totalSeconds : null);
    for (const [index, key] of keys.entries()) {
      if (times[index] === null) continue;
      const average = averages[key];
      average.count += 1;
      average.sum += times[index];
      if (Number.isFinite(routes[index].totalCostWon)) {
        average.priceCount += 1;
        average.priceSum += routes[index].totalCostWon;
      }
    }
    const values = objective === 'cost' ? routes.map((route) => route?.available ? route.totalCostWon : null) : times;
    if (values.every((value) => Number.isFinite(value) && value >= 0)) {
      comparableValues += 1;
      const hundredths = values.map((value) => Math.round(value * 100));
      const gap = Math.max(...hundredths) - Math.min(...hundredths);
      if (gap > maxGap) {
        maxGap = gap;
        maxSeeds = [scenario];
      } else if (gap === maxGap) {
        maxSeeds.push(scenario);
      }
    }

    if (times.includes(null)) continue;
    const ids = routes.map((route) => route.stop?.stationId);
    if (ids.every((id) => id !== null && id !== undefined && id !== '')) {
      comparableStops += 1;
      if (new Set(ids.map(String)).size > 1) differentStops += 1;
    }
  }
  return { averages, maxGap, maxSeeds, comparableValues, comparableStops, differentStops };
}

function renderBatchSummary(results, objective) {
  const summary = summarizeSeedBatch(results, objective);
  const isCost = objective === 'cost';
  const cards = comparisonModes.algorithms.keys.map((key) => {
    const { count, sum, priceCount, priceSum } = summary.averages[key];
    const price = priceCount ? numberLabel(priceSum / priceCount, '원', wholeNumber) : '—';
    const time = count ? preciseTimeLabel(sum / count) : '—';
    const sampleCount = isCost ? priceCount : count;
    const secondaryMetric = isCost ? `평균 시간 ${time}` : priceCount ? `평균 충전비 ${price}` : '';
    const detail = sampleCount ? [`${wholeNumber.format(sampleCount)}개 시드 기준`, secondaryMetric].filter(Boolean).join(' · ')
      : isCost ? '확인된 충전비 없음' : '계산된 경로 없음';
    const metric = isCost ? '평균 충전비' : '평균 시간';
    return [key, `${routeKinds[key].name} ${metric}`, isCost ? price : time, detail];
  });

  const gap = summary.maxGap;
  let gapLabel = '—';
  let gapDetail = isCost ? '세 충전비가 모두 확인된 시드 없음' : '세 경로가 모두 계산된 시드 없음';
  if (gap === 0) {
    gapLabel = '차이 없음';
    gapDetail = `${wholeNumber.format(summary.comparableValues)}개 시드 기준`;
  } else if (gap > 0) {
    gapLabel = isCost ? numberLabel(gap / 100, '원', energyNumber)
      : gap < 100 ? numberLabel(gap / 100, '초', energyNumber) : preciseTimeLabel(gap / 100);
    gapDetail = `시드 ${summary.maxSeeds.join(', ')}`;
  }
  cards.push(['gap', isCost ? '최대 충전비 차이' : '최대 시간 차이', gapLabel, gapDetail]);
  cards.push(['different-stops', '서로 다른 충전소', `${wholeNumber.format(summary.differentStops)}회`,
    summary.comparableStops ? `세 경로 모두 충전한 ${wholeNumber.format(summary.comparableStops)}개 시드 중` : '세 경로 모두 충전한 시드 없음']);

  $('batch-summary').replaceChildren(...cards.map(([key, title, value, detail]) => {
    const card = element('div', 'panel batch-summary-card');
    card.dataset.summary = key;
    const values = element('dd');
    values.append(element('strong', 'batch-summary-value', value), element('span', 'batch-summary-detail', detail));
    card.append(element('dt', '', title), values);
    return card;
  }));
}

function renderBatchAnalysis() {
  if (!batchComparison) return;
  const hasCostPlans = batchComparison.results.every((row) => hasAlgorithmResults(row.costAlgorithms));
  const objective = hasCostPlans ? batchObjective : 'time';
  const results = batchComparison.results.map((row) => ({ seed: row.seed, algorithms: routesForObjective(row, objective) }));
  renderObjectiveSwitch('batch-objective-switch', objective, hasCostPlans);
  renderBatchSummary(results, objective);
  renderBatchChart($('batch-chart'), results, preciseTimeLabel, objective);
}

function renderSeedBatch(data, trip) {
  batchComparison = data;
  const rows = data.results.map(({ seed: scenario, algorithms, costAlgorithms }) => {
    const row = element('tr');
    const heading = element('th', '', String(scenario).padStart(2, '0'));
    heading.scope = 'row';
    row.append(heading, ...comparisonModes.algorithms.keys.map((key) => batchCell(key,
      algorithms.find((result) => result.key === key), costAlgorithms?.find((result) => result.key === key))));
    return row;
  });
  renderBatchAnalysis();
  $('batch-results').replaceChildren(...rows);
  const { name } = vehicleProfiles[trip.vehicleProfile];
  $('batch-journey').textContent = `${trip.origin.label} → ${trip.destination.label} · ${name} ${numberLabel(trip.batteryKwh, ' kWh')} · 잔량 ${numberLabel(trip.socPercent, '%')}`;
  $('batch-note').hidden = !data.searchLimited;
  if (data.searchLimited) $('batch-note').textContent = `탐색 범위 내 후보 ${wholeNumber.format(data.candidateCount)}곳의 결과입니다.`;
  renderPriceBasis('batch-pricing', data.tariff,
    data.results.some(({ algorithms, costAlgorithms }) => [...algorithms, ...(costAlgorithms || [])]
      .some((route) => route.available && Number.isFinite(route.totalCostWon))));
  $('seed-comparison').hidden = false;
}

async function compareSeeds() {
  if (routeAbort || batchAbort || !ready || !form.reportValidity()) return;
  const trip = readTrip('batch-message');
  if (!trip) return;
  const controller = new AbortController();
  batchAbort = controller;
  updateActions();
  status('같은 여정으로 시드 10개를 계산하고 있습니다.', '', 'batch-message');
  try {
    const data = await request('/api/route/batch', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: controller.signal,
      body: JSON.stringify(trip),
    });
    if (batchAbort !== controller) return;
    if (!Array.isArray(data.results) || data.results.length !== 10) throw new Error('시드 10개의 결과를 확인할 수 없습니다.');
    if (!data.results.every((row) => hasAlgorithmResults(row?.algorithms))) {
      throw new Error('모든 시드에서 세 알고리즘의 결과를 확인할 수 없습니다.');
    }
    await fillMissingChargingCosts(data, data.results.flatMap(({ algorithms, costAlgorithms }) => [...algorithms, ...(costAlgorithms || [])]));
    if (batchAbort !== controller) return;
    renderSeedBatch(data, trip);
    status('', '', 'batch-message');
    if (visibleMode !== 'demo' && (document.activeElement === $('batch-button') || document.activeElement === document.body)) {
      $('seed-comparison-title').focus();
    }
  } catch (error) {
    if (batchAbort === controller && error.name !== 'AbortError') status(error.message, 'error', 'batch-message');
  } finally {
    if (batchAbort === controller) {
      batchAbort = null;
      updateActions();
    }
  }
}

function loadDemo() {
  for (const kind of Object.keys(fields)) if (pointIsValid(demo[kind])) selectPlace(kind, demo[kind]);
  vehicleField.value = demo.vehicleProfile;
  applyVehicleProfile();
  $('soc').value = demo.socPercent;
  checkedSeed(demo.seed);
  fitJourney();
}

async function start() {
  initMap();
  queueSimulation = mountQueueSimulation($('queue-simulation'), {
    request, time: preciseTimeLabel, draw: drawQueueSimulation, showMap: map ? showQueueMap : null,
    showMapStatus: showQueueMapStatus, showNetworkWaits, baselineWaits: () => waits,
  });
  for (const button of modeButtons) button.addEventListener('click', () => selectComparisonMode(button.dataset.comparisonMode));
  for (const [kind, input] of Object.entries(fields)) {
    attachSearch(kind, input);
    $(`pick-${kind}`).addEventListener('click', () => {
      const next = picking === kind ? '' : kind;
      applyPick(next);
      if (next && window.innerWidth <= 760) mapNode.scrollIntoView({ block: 'center' });
    });
  }
  document.addEventListener('pointerdown', (event) => {
    for (const kind of Object.keys(fields)) {
      if (event.target !== fields[kind] && !placeList[kind].contains(event.target)) hidePlaces(kind);
    }
  });
  document.addEventListener('keydown', (event) => { if (event.key === 'Escape') applyPick(''); });
  $('cancel-map-pick').addEventListener('click', () => applyPick(''));
  $('fit-button').addEventListener('click', fitJourney);
  $('station-toggle').addEventListener('change', (event) => {
    if (map && stationLayer) {
      if (event.target.checked) stationLayer.addTo(map);
      else stationLayer.remove();
    }
  });
  $('swap-button').addEventListener('click', () => {
    for (const kind of Object.keys(fields)) {
      lookups[kind].controller?.abort();
      clearTimeout(lookups[kind].timer);
      hidePlaces(kind);
    }
    [selected.origin, selected.destination] = [selected.destination, selected.origin];
    [fields.origin.value, fields.destination.value] = [fields.destination.value, fields.origin.value];
    redrawEndpoints();
    invalidateTrip();
    fitJourney();
  });
  $('demo-button').addEventListener('click', loadDemo);
  $('batch-button').addEventListener('click', compareSeeds);
  bindObjectiveSwitch('map-objective-switch', (objective) => {
    if (routeObjective === objective) return;
    routeObjective = objective;
    renderComparison();
    fitJourney();
  });
  bindObjectiveSwitch('batch-objective-switch', (objective) => {
    if (batchObjective === objective) return;
    batchObjective = objective;
    renderBatchAnalysis();
  });
  vehicleField.addEventListener('change', applyVehicleProfile);
  for (const id of ['capacity', 'soc']) $(id).addEventListener('input', invalidateTrip);
  form.addEventListener('submit', compare);
  if (window.location.hash === '#search-demo') selectComparisonMode('demo');
  status('충전소 데이터를 불러오고 있습니다.');
  try {
    const data = await request('/api/bootstrap');
    vehicleProfiles = data.vehicleProfiles;
    if (!vehicleProfiles?.['ray-ev'] || !vehicleProfiles.custom) throw new Error('서버에서 차량 설정을 불러올 수 없습니다.');
    demo = data.demo;
    stations = data.stations || [];
    queueSimulation.setCadence(data.queueUpdateIntervalSeconds);
    const seeds = data.seeds || [];
    populateSeeds(seeds);
    $('map-count').textContent = `연결 충전소 ${wholeNumber.format(stations.length)}곳`;
    plotStations();
    if (demo) {
      loadDemo();
      $('demo-button').disabled = false;
    } else {
      applyVehicleProfile();
      if (seeds.length) checkedSeed(seeds[0]);
    }
    ready = true;
    updateActions();
    status();
  } catch (error) {
    status(error.message, 'error');
  }
}

start();
