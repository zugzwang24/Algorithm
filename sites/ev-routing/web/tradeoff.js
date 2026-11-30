const basePolicies = [
  { key: 'fastest', label: '최단시간', color: '#087665', dash: '11 7' },
  { key: 'cheapest', label: '최저 충전비', color: '#175a97', dash: '4 8' },
  { key: 'withinAllowance', color: '#6d3f9b', dash: '2 7' },
];

const whole = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 0 });
const decimal = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 3 });
const seedValue = (seed) => seed === null ? 'none' : String(seed);
const seedLabel = (seed) => seed === null ? '대기 0분' : `시드 ${seed}`;
const won = (amount) => `${whole.format(amount)}원`;

function node(tag, className, text) {
  const item = document.createElement(tag);
  if (className) item.className = className;
  if (text !== undefined) item.textContent = text;
  return item;
}

function duration(value) {
  const seconds = Math.round(value);
  const hours = Math.floor(seconds / 3_600);
  const minutes = Math.floor(seconds / 60) % 60;
  return [hours && `${hours}시간`, minutes && `${minutes}분`, (seconds % 60 || !seconds) && `${seconds % 60}초`].filter(Boolean).join(' ');
}

function options(select, entries, selected) {
  select.replaceChildren(...entries.map(([value, name]) => new Option(name, value)));
  if (entries.some(([value]) => value === selected)) select.value = selected;
}

async function request(path, signal) {
  const response = await fetch(path, { signal, headers: { Accept: 'application/json' } });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || '충전비 비교 데이터를 불러오지 못했습니다.');
  return payload;
}

function metric(label, value) {
  const item = node('div');
  item.append(node('dt', '', label), node('dd', '', value));
  return item;
}

function renderCard(policy, plan, fastest) {
  const card = node('article', 'panel result-card tradeoff-card');
  card.dataset.policy = policy.key;
  const title = node('div', 'result-title');
  title.append(node('i', 'key-route tradeoff-swatch'), node('h3', '', policy.label));
  card.append(title);
  if (!plan) {
    card.append(node('p', 'empty-result', '이 조건에서 목적지까지 도달할 수 있는 계획을 찾지 못했습니다.'));
    return card;
  }

  const totals = node('dl', 'tradeoff-totals');
  totals.append(metric('총 소요시간', duration(plan.totalSeconds)), metric('예상 충전비', won(plan.totalCostWon)));
  card.append(totals);
  if (policy.key !== 'fastest' && fastest) {
    const delay = Math.max(0, plan.totalSeconds - fastest.totalSeconds);
    const saving = Math.max(0, fastest.totalCostWon - plan.totalCostWon);
    const delayText = delay > 0 && delay < 1 ? '1초 미만 추가' : delay > 0 ? `${duration(delay)} 추가` : '시간 동일';
    const savingText = saving > 0 && saving < 1 ? '1원 미만 절약' : saving > 0 ? `${won(saving)} 절약` : '충전비 동일';
    card.append(node('p', 'tradeoff-delta', `최단시간 대비 ${delayText} · ${savingText}`));
  } else {
    card.append(node('p', 'tradeoff-delta tradeoff-baseline', '비교 기준'));
  }
  const times = node('dl', 'result-times tradeoff-times');
  times.append(metric('주행', duration(plan.driveSeconds)), metric('대기', duration(plan.waitSeconds)),
    metric('충전', duration(plan.chargeSeconds)));
  card.append(times, node('p', 'result-detail tradeoff-journey-detail',
    `${decimal.format(plan.totalDistanceKm)} km · 도착 잔량 ${decimal.format(plan.arrivalSocPercent)}%`));
  const stopsTitle = plan.stops.length ? `충전 ${plan.stops.length}회` : '충전 없이 도착';
  card.append(node('h4', 'tradeoff-stops-title', stopsTitle));
  if (plan.stops.length) {
    const stops = node('ol', 'tradeoff-stops');
    for (const stop of plan.stops) {
      const row = node('li', 'tradeoff-stop');
      const power = stop.ratedPowerKw === stop.effectivePowerKw
        ? `${decimal.format(stop.ratedPowerKw)} kW` : `${decimal.format(stop.ratedPowerKw)} kW 정격 · ${decimal.format(stop.effectivePowerKw)} kW 적용`;
      row.append(
        node('strong', '', stop.name),
        node('p', '', `충전기 ${stop.chargerId} · ${power}`),
        node('p', '', `${decimal.format(stop.energyKwh)} kWh · ${decimal.format(stop.priceWonPerKwh)}원/kWh · ${won(stop.costWon)}`),
        node('p', '', `대기 ${duration(stop.waitSeconds)} · 충전 ${duration(stop.chargeSeconds)}`),
      );
      stops.append(row);
    }
    card.append(stops);
  }
  return card;
}

export function initTradeoff(root) {
  root.innerHTML = `
    <div class="panel tradeoff-controls">
      <div class="panel-heading"><h2>시간·충전비 비교</h2></div>
      <p class="comparison-note tradeoff-source" data-ref="coverage"></p>
      <div class="tradeoff-selects">
        <label class="unit-label" for="tradeoff-journey">실험 여정<select class="vehicle-select" id="tradeoff-journey" data-ref="journey" disabled></select></label>
        <label class="unit-label" for="tradeoff-soc">출발 잔량<select class="vehicle-select" id="tradeoff-soc" data-ref="soc" disabled></select></label>
        <label class="unit-label" for="tradeoff-seed">충전기 대기 조건<select class="vehicle-select" id="tradeoff-seed" data-ref="seed" disabled></select></label>
      </div>
      <p class="form-message" data-ref="status" role="status" aria-live="polite" hidden></p>
      <button class="secondary-button tradeoff-retry" type="button" data-ref="retry" hidden>다시 불러오기</button>
    </div>
    <div data-ref="results" hidden>
      <section class="comparison" aria-labelledby="tradeoff-plans-title">
        <div class="comparison-heading"><h2 id="tradeoff-plans-title">추천 계획</h2><span class="result-seed" data-ref="selectedSeed"></span></div>
        <p class="comparison-note" data-ref="pricing"></p>
        <div class="tradeoff-cards" data-ref="cards" aria-live="polite"></div>
      </section>
      <section class="panel tradeoff-map-panel" aria-labelledby="tradeoff-map-title">
        <div class="panel-heading tradeoff-map-heading">
          <div><h2 id="tradeoff-map-title">충전 경유 순서</h2><p class="field-hint">출발지, 충전소, 도착지를 순서대로 직선 연결했습니다.</p></div>
          <label class="unit-label" for="tradeoff-map-policy">표시 계획<select class="vehicle-select" id="tradeoff-map-policy" data-ref="mapPolicy"></select></label>
        </div>
        <div class="tradeoff-map" data-ref="map" role="region" aria-label="추천 계획의 충전 경유지 지도"></div>
        <div class="map-footer"><div class="map-legend tradeoff-legend" data-ref="legend"></div><p class="field-hint" data-ref="mapStatus" hidden></p></div>
      </section>
      <section class="comparison" aria-labelledby="tradeoff-seeds-title">
        <div class="comparison-heading"><h2 id="tradeoff-seeds-title">대기 조건별 비교</h2></div>
        <p class="comparison-note" data-ref="seedSummary"></p>
        <div class="panel batch-panel tradeoff-seed-panel" tabindex="0" role="region" aria-label="대기 조건별 시간과 충전비 표">
          <table class="batch-table tradeoff-seed-table" aria-labelledby="tradeoff-seeds-title">
            <thead><tr data-ref="seedHeader"></tr></thead><tbody data-ref="seedRows"></tbody>
          </table>
        </div>
      </section>
    </div>`;
  const refs = Object.fromEntries([...root.querySelectorAll('[data-ref]')].map((item) => [item.dataset.ref, item]));
  let policies;
  let catalog;
  let journeyData;
  let controller;
  let activeSeed;
  let loading = false;
  let map;
  let routeLayer;

  function setStatus(message, error = false) {
    refs.status.textContent = message;
    refs.status.hidden = !message;
    refs.status.dataset.tone = error ? 'error' : '';
    refs.retry.hidden = !error;
  }

  function pickScenario(choices) {
    return choices.find(({ seed }) => seedValue(seed) === activeSeed) || choices[0];
  }

  function updateMap() {
    if (root.hidden || !journeyData) return;
    if (!globalThis.L) {
      refs.mapStatus.textContent = '지도를 불러오지 못했습니다.';
      refs.mapStatus.hidden = false;
      refs.map.hidden = true;
      refs.mapPolicy.disabled = true;
      return;
    }
    const L = globalThis.L;
    if (!map) {
      map = L.map(refs.map, { scrollWheelZoom: false, minZoom: 5, maxZoom: 18 }).setView([36.35, 127.83], 7);
      map.attributionControl.setPrefix(false);
      const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
        maxZoom: 18,
      }).addTo(map);
      let hasTiles = false;
      tiles.on('tileload', () => { hasTiles = true; refs.mapStatus.hidden = true; });
      tiles.on('tileerror', () => {
        if (!hasTiles) {
          refs.mapStatus.textContent = '배경 지도를 불러올 수 없어 격자로 표시합니다.';
          refs.mapStatus.hidden = false;
        }
      });
      routeLayer = L.layerGroup().addTo(map);
      new ResizeObserver(() => map.invalidateSize({ pan: false })).observe(refs.map);
    }
    map.invalidateSize({ pan: false });
    routeLayer.clearLayers();
    const { points, scenarios } = journeyData;
    const { plans } = pickScenario(scenarios);
    const routeKeys = refs.mapPolicy.value === 'all' ? policies : policies.filter(({ key }) => key === refs.mapPolicy.value);
    const bounds = [];
    const endpoints = new Map();
    for (const policy of routeKeys) {
      const plan = plans[policy.key];
      if (!plan) continue;
      const start = points[plan.nodes[0]];
      const end = points[plan.nodes.at(-1)];
      const passedPoints = plan.nodes.map((id) => points[id]).filter(Boolean);
      const stops = plan.stops.map(({ stationId }) => points[stationId] || passedPoints.find((point) => point.stationId === stationId));
      const path = [start, ...stops, end];
      const latLngs = path.filter(Boolean).map(({ lat, lon }) => [lat, lon]);
      bounds.push(...latLngs);
      if (latLngs.length === path.length) {
        L.polyline(latLngs, { color: policy.color, opacity: .92, weight: 4, dashArray: policy.dash, interactive: false }).addTo(routeLayer);
      }
      for (const stop of stops.filter(Boolean)) {
        L.circleMarker([stop.lat, stop.lon], { radius: 6, weight: 3, color: policy.color, fillColor: '#fff', fillOpacity: 1 })
          .bindTooltip(node('span', '', stop.label)).addTo(routeLayer);
      }
      if (start) endpoints.set('출발', start);
      if (end) endpoints.set('도착', end);
    }
    for (const [label, point] of endpoints) {
      L.circleMarker([point.lat, point.lon], { radius: 7, weight: 3, color: '#fff', fillColor: '#142238', fillOpacity: 1 })
        .bindTooltip(node('span', '', `${label} · ${point.label}`)).addTo(routeLayer);
    }
    if (bounds.length) map.fitBounds(L.latLngBounds(bounds), { padding: [32, 32], maxZoom: 13, animate: false });
  }

  function selectSeed() {
    const scenario = pickScenario(journeyData.scenarios);
    activeSeed = seedValue(scenario.seed);
    refs.seed.value = activeSeed;
    refs.selectedSeed.textContent = seedLabel(scenario.seed);
    refs.cards.replaceChildren(...policies.map((policy) => renderCard(policy, scenario.plans[policy.key], scenario.plans.fastest)));
    for (const row of refs.seedRows.rows) {
      row.dataset.selected = String(row.dataset.seed === activeSeed);
      row.querySelector('button').setAttribute('aria-pressed', row.dataset.selected);
    }
    updateMap();
  }

  function renderScenarios() {
    const { scenarios } = journeyData;
    options(refs.seed, scenarios.map(({ seed }) => [seedValue(seed), seedLabel(seed)]), activeSeed);
    refs.seed.disabled = false;
    const savings = scenarios.filter(({ seed, plans }) => seed !== null && plans.fastest && plans.withinAllowance
      && plans.withinAllowance.totalCostWon < plans.fastest.totalCostWon);
    const seededCount = scenarios.filter(({ seed }) => seed !== null).length;
    refs.seedSummary.textContent = `${seededCount}개 시드 중 ${savings.length}개에서 ${duration(catalog.settings.timeAllowanceSeconds)} 이내에 충전비를 줄였어요. 대기 조건을 누르면 해당 계획을 확인할 수 있어요.`;
    refs.seedRows.replaceChildren(...scenarios.map(({ seed, plans }) => {
      const row = node('tr');
      row.dataset.seed = seedValue(seed);
      const heading = node('th');
      heading.scope = 'row';
      const button = node('button', 'tradeoff-seed-button', seedLabel(seed));
      button.type = 'button';
      button.addEventListener('click', () => { activeSeed = seedValue(seed); selectSeed(); });
      heading.append(button);
      row.append(heading, ...policies.map(({ key }) => {
        const cell = node('td');
        cell.dataset.policy = key;
        const plan = plans[key];
        if (plan) cell.append(node('strong', 'tradeoff-seed-time', duration(plan.totalSeconds)),
          node('span', 'tradeoff-seed-cost', `${won(plan.totalCostWon)} · ${plan.stops.length}회 충전`));
        else cell.textContent = '계획 없음';
        return cell;
      }));
      return row;
    }));
    refs.results.hidden = false;
    selectSeed();
  }

  async function loadScenarios() {
    controller?.abort();
    const current = new AbortController();
    controller = current;
    refs.results.hidden = true;
    refs.seed.disabled = true;
    setStatus('선택한 여정의 실험 결과를 불러오고 있습니다.');
    const query = new URLSearchParams({ journey: refs.journey.value, soc: refs.soc.value });
    try {
      const data = await request(`/api/tradeoffs/scenarios?${query}`, current.signal);
      if (controller !== current) return;
      if (!data.scenarios?.length || !data.points) throw new Error('선택한 조건의 실험 결과가 없습니다.');
      journeyData = data;
      setStatus('');
      renderScenarios();
    } catch (error) {
      if (controller === current && error.name !== 'AbortError') setStatus(error.message, true);
    } finally {
      if (controller === current) controller = undefined;
    }
  }

  function chooseJourney(preferredSoc = refs.soc.value) {
    const journey = catalog.journeys.find(({ id }) => id === refs.journey.value);
    if (!journey) return;
    options(refs.soc, journey.socLevels.map((value) => [String(value), `${value}%`]), String(preferredSoc));
    if (!journey.socLevels.includes(Number(preferredSoc)) && journey.socLevels.includes(catalog.defaultSocPercent)) {
      refs.soc.value = String(catalog.defaultSocPercent);
    }
    refs.soc.disabled = false;
    loadScenarios();
  }

  async function show() {
    if (catalog) {
      if (!refs.results.hidden) updateMap();
      return;
    }
    if (loading) return;
    loading = true;
    setStatus('비교할 수 있는 실험 여정을 불러오고 있습니다.');
    try {
      const data = await request('/api/tradeoffs');
      if (!data.journeys?.length || !data.settings) throw new Error('저장된 시간·충전비 실험이 없습니다.');
      const { tariff, arrivalReservePercent } = data.settings;
      refs.coverage.textContent = `저장된 실험 여정 · ${data.settings.vehicle} ${decimal.format(data.settings.batteryKwh)} kWh · 도착 잔량 ${arrivalReservePercent}% 이상`;
      refs.pricing.textContent = `${tariff.paymentProfile}(${tariff.asOf}) 기준 예상 충전비입니다. 충전기별 대기는 시뮬레이션이며, 절충안은 최단시간보다 최대 ${duration(data.settings.timeAllowanceSeconds)} 더 걸릴 수 있습니다.`;
      if (tariff.sourceUrl) {
        const source = node('a', 'tradeoff-source-link', '요금표');
        source.href = tariff.sourceUrl;
        source.target = '_blank';
        source.rel = 'noreferrer';
        refs.pricing.append(' ', source);
      }
      options(refs.journey, data.journeys.map(({ id, originName, destinationName, category }) =>
        [id, `${originName} → ${destinationName} · ${category}`]), data.defaultJourneyId);
      catalog = data;
      activeSeed = seedValue(data.defaultSeed);
      configurePolicies(data.settings.timeAllowanceSeconds);
      refs.journey.disabled = false;
      chooseJourney(data.defaultSocPercent);
    } catch (error) {
      setStatus(error.message, true);
    } finally {
      loading = false;
    }
  }

  function configurePolicies(allowance) {
    policies = basePolicies.map((policy) => policy.key === 'withinAllowance'
      ? { ...policy, label: `${duration(allowance)} 이내 최저가` } : policy);
    const seedHeading = node('th', '', '대기 조건');
    seedHeading.scope = 'col';
    refs.seedHeader.replaceChildren(seedHeading);
    refs.legend.replaceChildren();
    for (const policy of policies) {
      const entry = node('span', 'tradeoff-legend-entry');
      entry.dataset.policy = policy.key;
      entry.append(node('i', 'key-route tradeoff-swatch'), policy.label);
      refs.legend.append(entry);
      const column = node('th', '', policy.label);
      column.scope = 'col';
      refs.seedHeader.append(column);
    }
    options(refs.mapPolicy, [['all', '전체'], ...policies.map(({ key, label }) => [key, label])], 'all');
  }
  refs.mapPolicy.addEventListener('change', updateMap);
  refs.retry.addEventListener('click', () => catalog ? loadScenarios() : show());
  refs.journey.addEventListener('change', () => chooseJourney());
  refs.soc.addEventListener('change', loadScenarios);
  refs.seed.addEventListener('change', () => { activeSeed = refs.seed.value; selectSeed(); });
  return { show };
}
