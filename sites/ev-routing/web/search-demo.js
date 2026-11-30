import { initPriorityGuide } from './algorithm-guide.js';
import { initChargeGuide } from './charge-guide.js';
import { renderJourney } from './search-demo-journey.js';

const algorithmDetails = {
  dijkstra: { name: '다익스트라', formula: 'g', description: '지금까지 걸린 시간이 가장 짧은 상태부터 확인합니다.' },
  astar: { name: '표준 A*', formula: 'g + h', description: '지금까지 걸린 시간에 남은 시간의 하한을 더해 확인 순서를 정합니다.' },
  greedy: { name: 'Greedy Best-First', formula: 'h', description: '목적지까지 남은 시간의 하한이 가장 작은 상태부터 확인합니다.' },
  'incremental-astar': { name: '증분 충전 A*', formula: 'g + h', description: '표준 A*와 같은 점수를 쓰며, 잔량을 1%p 올리는 충전과 주행을 따로 검토합니다.' },
};
const chargeActions = { 'charge-start': '충전 시작', 'charge-continue': '1% 더 충전' };

const numberFormat = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 2 });

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function timeLabel(seconds, precise = false) {
  if (!Number.isFinite(seconds)) return '—';
  const ticks = precise ? 100 : 1;
  const value = Math.round(seconds * ticks);
  const hours = Math.floor(value / (3600 * ticks));
  const minutes = Math.floor(value / (60 * ticks)) % 60;
  const remaining = value % (60 * ticks) / ticks;
  const parts = [];
  if (hours) parts.push(`${hours}시간`);
  if (minutes) parts.push(`${minutes}분`);
  if (remaining || !parts.length) parts.push(`${numberFormat.format(remaining)}초`);
  return parts.join(' ');
}

function setOptions(select, values, selected) {
  select.replaceChildren(...values.map(([value, label]) => new Option(label, value)));
  if (values.some(([value]) => value === selected)) select.value = selected;
}

function metric(label, value) {
  const group = element('div');
  group.append(element('dt', label), element('dd', value));
  return group;
}

function edgeKey(from, to) {
  return `${from}/${to}`;
}

function drawEdge(context, from, to, color, width, dashed) {
  const angle = Math.atan2(to.y - from.y, to.x - from.x);
  const start = { x: from.x + Math.cos(angle) * 13, y: from.y + Math.sin(angle) * 13 };
  const end = { x: to.x - Math.cos(angle) * 15, y: to.y - Math.sin(angle) * 15 };
  context.beginPath();
  context.strokeStyle = color;
  context.lineWidth = width;
  context.setLineDash(dashed ? [5, 5] : []);
  context.moveTo(start.x, start.y);
  context.lineTo(end.x, end.y);
  context.stroke();
  context.setLineDash([]);
  context.beginPath();
  context.fillStyle = color;
  context.moveTo(end.x, end.y);
  context.lineTo(end.x - 7 * Math.cos(angle - .53), end.y - 7 * Math.sin(angle - .53));
  context.lineTo(end.x - 7 * Math.cos(angle + .53), end.y - 7 * Math.sin(angle + .53));
  context.closePath();
  context.fill();
}

export function initSearchDemo(root) {
  root.innerHTML = `
    <div class="algorithm-guide-tabs" role="group" aria-label="탐색 시연 보기">
      <button type="button" data-guide-view="trace" aria-pressed="true" aria-controls="search-demo-trace">도로망 탐색</button>
      <button type="button" data-guide-view="priority" aria-pressed="false" aria-controls="search-demo-priority">후보 선택 예시</button>
      <button type="button" data-guide-view="charge" aria-pressed="false" aria-controls="search-demo-charge">충전 계산 비교</button>
    </div>
    <div id="search-demo-charge" data-ref="chargeGuide" hidden></div>
    <div id="search-demo-priority" data-ref="priorityGuide" hidden></div>
    <div id="search-demo-trace" data-ref="traceGuide">
    <div class="panel search-demo-controls">
      <div class="panel-heading"><h2>출발부터 도착까지 어떻게 계산할까?</h2></div>
      <p class="comparison-note">가상 도로망에서 검토한 도로와 충전, 잔량 변화를 단계별로 확인합니다. 최종 주행 경로에서 선택한 길과 충전 계획을 볼 수 있습니다.</p>
      <div class="search-demo-selects">
        <label class="unit-label" for="search-demo-scenario">도로·충전 조건<select class="vehicle-select" id="search-demo-scenario" data-ref="scenario" disabled></select></label>
        <label class="unit-label" for="search-demo-algorithm">알고리즘<select class="vehicle-select" id="search-demo-algorithm" data-ref="algorithm" disabled></select></label>
      </div>
      <p class="field-hint search-demo-scenario-note" data-ref="scenarioNote"></p>
      <p class="form-message" data-ref="status" role="status" hidden></p>
      <button class="secondary-button search-demo-retry" data-action="retry" type="button" hidden>다시 불러오기</button>
    </div>
    <div data-ref="content" hidden>
      <div class="search-demo-workspace">
        <section class="panel search-demo-diagram" aria-labelledby="search-demo-graph-title">
          <div class="search-demo-graph-heading">
            <div class="panel-heading"><h2 id="search-demo-graph-title">도로 연결</h2><span class="result-seed" data-ref="stage"></span></div>
            <div class="search-demo-graph-tools">
              <div class="search-demo-map-switch" role="group" aria-label="도로망 보기">
                <button type="button" data-action="show-exploration" aria-pressed="true" aria-controls="search-demo-inspect search-demo-graph">탐색 과정</button>
                <button type="button" data-action="show-route" aria-pressed="false" aria-controls="search-demo-journey search-demo-graph">최종 주행 경로</button>
              </div>
              <div class="search-demo-buttons" data-ref="transport" role="group" aria-label="탐색 재생">
                <button class="secondary-button" data-action="reset" type="button">처음</button>
                <button class="secondary-button" data-action="previous" type="button">이전 단계</button>
                <button class="primary-button search-demo-play" data-action="play" type="button">재생</button>
                <button class="secondary-button" data-action="next" type="button">다음 단계</button>
              </div>
            </div>
          </div>
          <div class="search-demo-graph" id="search-demo-graph" data-ref="graph" role="region" aria-label="가상 도로망과 탐색 위치">
            <canvas data-ref="canvas" aria-hidden="true"></canvas>
            <ul class="search-demo-map-labels" data-ref="labels" aria-label="그래프의 위치"></ul>
          </div>
          <div class="search-demo-legend" aria-label="탐색 그래프 범례">
            <span data-ref="currentLegend"><i class="search-demo-dot current"></i>지금 검토하는 연결</span>
            <span data-ref="expandedLegend"><i class="search-demo-dot expanded"></i>이전에 검토한 정점</span>
            <span data-ref="routeLegend" hidden><i class="search-demo-dot route"></i>선택한 도로와 정점</span>
            <span data-ref="chargeLegend" hidden><i class="search-demo-dot charge"></i>충전하는 정점</span>
            <span data-ref="closedLegend" hidden><i class="search-demo-dot closed"></i>통제 구간</span>
          </div>
          <div class="search-demo-replay" data-ref="replay">
            <label class="unit-label search-demo-slider" for="search-demo-step">탐색 단계<input id="search-demo-step" data-ref="slider" type="range" min="0" max="0" value="0"></label>
            <details class="search-demo-history" data-ref="historyDetails">
              <summary>전체 탐색 기록 <span data-ref="historyCount"></span></summary>
              <p class="field-hint">도로와 잔량 후보를 검토한 순서입니다. 같은 정점의 다른 잔량도 따로 기록합니다.</p>
              <ol data-ref="history" aria-label="탐색 단계별 정점과 배터리 잔량"></ol>
            </details>
          </div>
        </section>
        <section class="panel search-demo-inspector" id="search-demo-inspect" data-ref="inspector" aria-labelledby="search-demo-state-title">
          <div class="panel-heading"><h2 id="search-demo-state-title" data-ref="stateTitle" tabindex="-1">이번에 검토하는 연결</h2></div>
          <div aria-live="polite">
            <ol class="search-demo-actions" data-ref="actions"></ol>
            <p class="search-demo-transition" data-ref="transition" hidden></p>
          </div>
          <button class="secondary-button search-demo-next-charge" data-action="next-charge" type="button">다음 충전 후보</button>
          <div class="search-demo-score">
            <h3>후보를 고르는 점수</h3>
            <p class="field-hint" data-ref="formula"></p>
            <dl class="search-demo-costs" data-ref="costs"></dl>
          </div>
          <div class="search-demo-station-list" data-ref="stations"></div>
          <details class="search-demo-leg-list"><summary>도로 구간과 주행시간</summary><ul data-ref="legs"></ul></details>
        </section>
        <section class="panel search-demo-inspector" id="search-demo-journey" data-ref="journey" hidden></section>
      </div>
      <section class="comparison" aria-labelledby="search-demo-results-title">
        <div class="comparison-heading"><h2 id="search-demo-results-title">최종 해 비교</h2></div>
        <p class="comparison-note">같은 출발 잔량과 도착 조건에서 얻은 총시간, 충전 계획, 확장 상태 수입니다. 마지막 단계에서는 도착을 확인하고 탐색을 마칩니다.</p>
        <div class="search-demo-results" data-ref="results"></div>
      </section>
    </div>
    </div>`;

  const refs = Object.fromEntries([...root.querySelectorAll('[data-ref]')].map((item) => [item.dataset.ref, item]));
  const buttons = Object.fromEntries([...root.querySelectorAll('[data-action]')].map((item) => [item.dataset.action, item]));
  const guideButtons = [...root.querySelectorAll('[data-guide-view]')];
  const guides = { priority: refs.priorityGuide, charge: refs.chargeGuide, trace: refs.traceGuide };
  initPriorityGuide(refs.priorityGuide, openChargeGuide);
  initChargeGuide(refs.chargeGuide, openIncrementalTrace);
  let guideView = 'trace';
  let catalog;
  let scenario;
  let algorithm;
  let step = 0;
  let showingRoute = false;
  let timer;
  let loading;

  function names() {
    return new Map(scenario.nodes.map(({ id, label }) => [id, label]));
  }

  function renderHistory(labels) {
    refs.historyCount.textContent = `${algorithm.trace.length}단계`;
    refs.history.replaceChildren(...algorithm.trace.map((frame, index) => {
      const item = element('li');
      const button = element('button');
      button.type = 'button';
      button.dataset.step = index + 1;
      const action = chargeActions[frame.action];
      const label = labels.get(frame.node);
      const previous = labels.get(frame.fromNode);
      const title = action ? `${label} · ${action}` : previous ? `${previous} → ${label}` : label;
      button.append(element('span', `${index + 1}단계`), element('strong', title),
        element('span', `잔량 ${frame.socPercent}%`));
      item.append(button);
      return item;
    }));
  }

  function highlightHistory() {
    refs.history.querySelector('[aria-current]')?.removeAttribute('aria-current');
    const current = refs.history.children[step - 1]?.firstElementChild;
    if (!current) {
      refs.history.scrollTop = 0;
      return;
    }
    current.setAttribute('aria-current', 'step');
    if (!refs.historyDetails.open || root.hidden) return;
    const viewport = refs.history.getBoundingClientRect();
    const bounds = current.getBoundingClientRect();
    if (bounds.top < viewport.top) refs.history.scrollTop += bounds.top - viewport.top;
    if (bounds.bottom > viewport.bottom) refs.history.scrollTop += bounds.bottom - viewport.bottom;
  }

  function drawGraph() {
    if (root.hidden || guideView !== 'trace' || !algorithm) return;
    const { width, height } = refs.graph.getBoundingClientRect();
    if (!width || !height) return;
    const context = refs.canvas.getContext('2d');
    if (!context) return;
    const ratio = window.devicePixelRatio || 1;
    refs.canvas.width = Math.round(width * ratio);
    refs.canvas.height = Math.round(height * ratio);
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.lineCap = 'round';
    const xInset = Math.min(58, Math.max(32, width * .12));
    const yInset = 32;
    const points = new Map(scenario.nodes.map((node) => [node.id, {
      x: xInset + node.x * (width - 2 * xInset),
      y: yInset + node.y * (height - 2 * yInset - 18),
    }]));
    const frames = algorithm.trace.slice(0, step);
    const current = frames.at(-1);
    const activeNode = !showingRoute ? current?.node ?? scenario.origin : undefined;
    const priorNode = !showingRoute ? current?.fromNode : undefined;
    const consideredEdges = new Set(frames.filter(({ node, fromNode }) => fromNode != null && fromNode !== node)
      .map(({ node, fromNode }) => edgeKey(fromNode, node)));
    const expanded = new Set(frames.map(({ node }) => node));
    const routeLegs = showingRoute && algorithm.available ? algorithm.steps : [];
    const routeEdges = new Set(routeLegs.map(({ from, to }) => edgeKey(from, to)));
    const routeSoc = new Map(routeLegs.map(({ to, arrivalSocPercent }) => [to, arrivalSocPercent]));
    const routeCharges = new Map(routeLegs.filter(({ charge }) => charge).map((leg) => [leg.from, leg]));
    if (routeLegs.length) routeSoc.set(scenario.origin, scenario.initialSocPercent);
    const activeCharge = !showingRoute && current?.charge ? current.fromNode : undefined;
    for (const leg of scenario.legs) {
      const from = points.get(leg.from);
      const to = points.get(leg.to);
      if (!from || !to) continue;
      const key = edgeKey(leg.from, leg.to);
      const active = priorNode === leg.from && activeNode === leg.to;
      const final = routeEdges.has(key);
      const considered = !showingRoute && consideredEdges.has(key);
      const color = leg.closed ? '#b84a53' : final ? '#087665' : active ? '#6d3f9b' : considered ? '#7295b6' : '#a9bcca';
      drawEdge(context, from, to, color, active || final ? 3.7 : 1.7, leg.closed);
    }
    for (const leg of scenario.legs) {
      const from = points.get(leg.from);
      const to = points.get(leg.to);
      const x = (from.x + to.x) / 2;
      const y = (from.y + to.y) / 2 - (width < 380 ? 10 : 13);
      const label = leg.closed ? '통제' : timeLabel(leg.driveSeconds);
      context.font = `700 ${width < 380 ? 10 : 11}px system-ui`;
      context.textAlign = 'center';
      context.textBaseline = 'middle';
      const labelWidth = context.measureText(label).width + 9;
      context.fillStyle = '#f4f9fa';
      context.fillRect(x - labelWidth / 2, y - 7, labelWidth, 14);
      context.fillStyle = leg.closed ? '#853340' : '#365469';
      context.fillText(label, x, y);
    }
    for (const location of scenario.nodes) {
      const { id, kind } = location;
      const { x, y } = points.get(id);
      const isCurrent = activeNode === id;
      const chosen = routeSoc.has(id);
      const isCharging = activeCharge === id || routeCharges.has(id);
      const color = isCurrent || priorNode === id ? '#6d3f9b'
        : chosen ? '#087665' : !showingRoute && expanded.has(id) ? '#175a97' : '#647f91';
      if (isCharging) {
        context.beginPath();
        context.arc(x, y, 17, 0, Math.PI * 2);
        context.fillStyle = '#ffebcc';
        context.fill();
        context.strokeStyle = '#a26419';
        context.lineWidth = 1.8;
        context.stroke();
      }
      context.beginPath();
      context.arc(x, y, isCurrent ? 12 : 9, 0, Math.PI * 2);
      context.fillStyle = isCurrent || chosen ? color : kind === 'station' ? '#ddf7ed' : '#fff';
      context.fill();
      context.strokeStyle = color;
      context.lineWidth = isCurrent ? 3.5 : 2.2;
      context.stroke();
      if (kind === 'station') {
        context.fillStyle = isCurrent || chosen ? '#fff' : '#087665';
        context.font = 'bold 10px system-ui';
        context.textAlign = 'center';
        context.textBaseline = 'middle';
        context.fillText('⚡', x, y);
      }
    }
    refs.labels.replaceChildren(...scenario.nodes.map(({ id, label }) => {
      const point = points.get(id);
      const item = element('li', label, 'search-demo-map-label');
      item.style.left = `${point.x}px`;
      item.style.top = `${point.y + 19}px`;
      if (id === activeNode) item.dataset.current = 'true';
      if (routeSoc.has(id)) item.dataset.route = 'true';
      const charge = routeCharges.get(id);
      const soc = showingRoute ? routeSoc.get(id) : id === activeNode
        ? current?.socPercent ?? scenario.initialSocPercent : id === priorNode ? current.fromSocPercent : undefined;
      if (charge) item.append(element('span', `${charge.startSocPercent}% → ${charge.departureSocPercent}%`));
      else if (Number.isFinite(soc)) item.append(element('span', `잔량 ${soc}%`));
      return item;
    }));
  }

  function stopPlayback() {
    clearInterval(timer);
    timer = undefined;
    buttons.play.textContent = step === algorithm?.trace.length && step ? '다시 재생' : '재생';
  }

  function nextChargeIndex() {
    return algorithm.trace.findIndex(({ charge }, index) => index >= step && charge);
  }

  function addAction(kind, title, detail) {
    const item = element('li');
    item.dataset.kind = kind;
    item.append(element('strong', title), element('span', detail));
    refs.actions.append(item);
  }

  function renderActions(frame, labels) {
    refs.actions.replaceChildren();
    const current = labels.get(frame?.node ?? scenario.origin);
    const from = labels.get(frame?.fromNode);
    const driving = from && frame.fromNode !== frame.node;
    let message = '';
    if (frame?.charge) {
      const { charge, fromSocPercent, departureSocPercent } = frame;
      const wait = frame.action === 'charge-continue' ? '추가 대기 없음' : `대기 ${timeLabel(charge.waitSeconds)}`;
      const duration = `충전 ${timeLabel(charge.chargeSeconds, true)}`;
      addAction('charge', `${charge.name} · ${chargeActions[frame.action] ?? '충전'}`,
        `잔량 ${fromSocPercent}% → ${departureSocPercent}% · ${numberFormat.format(charge.energyKwh)} kWh · ${wait} · ${duration}`);
    }
    if (driving) {
      const leg = scenario.legs.find(({ from: origin, to }) => origin === frame.fromNode && to === frame.node);
      addAction('drive', `${from} → ${current}`,
        `주행 ${timeLabel(leg?.driveSeconds)} · 잔량 ${frame.departureSocPercent}% → ${frame.socPercent}%`);
    }
    if (!from) addAction('start', `${current} · 잔량 ${frame?.socPercent ?? scenario.initialSocPercent}%`, '여기서 탐색을 시작합니다.');
    if (!frame) {
      message = '재생하거나 다음 단계로 이동하면 검토하는 연결이 표시됩니다.';
    } else if (frame.goal) {
      message = `도착 잔량 ${scenario.arrivalReservePercent}% 이상을 만족했습니다. 선택한 길은 최종 주행 경로에서 확인할 수 있습니다.`;
    } else if (step === algorithm.trace.length && !algorithm.available) {
      message = '현재 조건에서 도착할 경로를 찾지 못했습니다.';
    }
    refs.transition.textContent = message;
    refs.transition.hidden = !message;
  }

  function renderStep() {
    const frame = algorithm.trace[step - 1];
    const info = algorithmDetails[algorithm.key];
    refs.stage.textContent = showingRoute ? (algorithm.available ? '확정 경로' : '경로 없음') : `${step} / ${algorithm.trace.length} 탐색 단계`;
    refs.slider.value = step;
    refs.slider.setAttribute('aria-valuetext', `${algorithm.trace.length}단계 중 ${step}단계`);
    buttons.reset.disabled = step === 0;
    buttons.previous.disabled = step === 0;
    buttons.next.disabled = step >= algorithm.trace.length;
    buttons.play.disabled = algorithm.trace.length === 0;
    buttons['next-charge'].disabled = nextChargeIndex() < 0;
    if (!timer) stopPlayback();
    highlightHistory();
    renderActions(frame, names());
    refs.costs.replaceChildren(metric('지금까지 걸린 시간 g', timeLabel(frame?.elapsedSeconds, true)));
    if (algorithm.key !== 'dijkstra') {
      refs.costs.append(metric('남은 시간의 하한 h', timeLabel(frame?.heuristicSeconds, true)));
    }
    refs.costs.append(metric(`이 후보의 점수 ${info.formula}`, timeLabel(frame?.prioritySeconds, true)));
    refs.chargeLegend.hidden = showingRoute ? !algorithm.chargingStops : !frame?.charge;
    drawGraph();
  }

  function setStep(value) {
    step = Math.max(0, Math.min(value, algorithm.trace.length));
    if (step === algorithm.trace.length) stopPlayback();
    renderStep();
  }

  function selectAlgorithm() {
    stopPlayback();
    algorithm = scenario.algorithms.find(({ key }) => key === refs.algorithm.value);
    const labels = names();
    refs.slider.max = algorithm.trace.length;
    refs.slider.disabled = algorithm.trace.length === 0;
    refs.formula.textContent = algorithmDetails[algorithm.key].description;
    renderJourney(refs.journey, scenario, algorithm, timeLabel);
    renderHistory(labels);
    setStep(0);
  }

  function showMapView(route) {
    stopPlayback();
    showingRoute = route;
    buttons['show-route'].setAttribute('aria-pressed', String(route));
    buttons['show-exploration'].setAttribute('aria-pressed', String(!route));
    refs.inspector.hidden = refs.transport.hidden = refs.replay.hidden = route;
    refs.currentLegend.hidden = refs.expandedLegend.hidden = route;
    refs.journey.hidden = refs.routeLegend.hidden = !route;
    refs.graph.setAttribute('aria-label', route ? '가상 도로망에서 선택한 주행 경로' : '가상 도로망과 탐색 위치');
    renderStep();
  }

  function renderResults() {
    const minimum = Math.min(...scenario.algorithms.filter(({ available }) => available).map(({ totalSeconds }) => totalSeconds));
    refs.results.dataset.algorithmCount = scenario.algorithms.length;
    refs.results.replaceChildren(...scenario.algorithms.map((result) => {
      const card = element('article', undefined, 'panel result-card search-demo-result');
      card.dataset.algorithm = result.key;
      const title = element('div', undefined, 'result-title');
      title.append(element('i', undefined, `key-route key-${result.key}`), element('h3', algorithmDetails[result.key].name));
      card.append(title, element('p', result.available ? timeLabel(result.totalSeconds) : '경로 없음', 'result-total'));
      const difference = result.totalSeconds - minimum;
      if (result.available) {
        const detail = difference > 0 ? `최소시간보다 ${timeLabel(difference)} 더 걸림` : '최소시간과 일치';
        card.append(element('p', detail, 'result-detail'));
      }
      card.append(element('p', `확장 상태 ${numberFormat.format(result.expandedStates)}개`, 'search-demo-results-count'));
      if (result.available) {
        const chargeSteps = result.steps.filter(({ charge }) => charge);
        const chargeText = chargeSteps.length
          ? `충전 ${chargeSteps.length}회 · ${chargeSteps.map(({ charge }) => `${charge.name} ${numberFormat.format(charge.energyKwh)}kWh`).join(' → ')}`
          : '충전 없이 주행';
        card.append(element('p', chargeText, 'search-demo-results-charges'));
      }
      return card;
    }));
  }

  function selectScenario(algorithmKey = refs.algorithm.value || 'dijkstra') {
    scenario = catalog.scenarios.find(({ id }) => id === refs.scenario.value);
    const labels = names();
    refs.scenarioNote.textContent = `${scenario.description} 출발 ${scenario.initialSocPercent}% · 도착 ${scenario.arrivalReservePercent}% 이상`;
    const stationTitle = element('h3', '충전소 조건');
    const stations = element('ul');
    for (const [id, station] of Object.entries(scenario.stations || {})) {
      const ratedPower = `${numberFormat.format(station.ratedPowerKw)}kW`;
      const power = station.ratedPowerKw === station.effectivePowerKw
        ? ratedPower : `${ratedPower} 정격 · ${numberFormat.format(station.effectivePowerKw)}kW 적용`;
      stations.append(element('li', `${labels.get(id)} · ${power} · 대기 ${timeLabel(station.waitSeconds)}`));
    }
    refs.stations.replaceChildren(stationTitle, stations);
    refs.legs.replaceChildren(...scenario.legs.map((leg) => element('li',
      `${labels.get(leg.from)} → ${labels.get(leg.to)} · ${leg.closed ? '통제' : timeLabel(leg.driveSeconds)}`)));
    refs.closedLegend.hidden = !scenario.legs.some(({ closed }) => closed);
    setOptions(refs.algorithm, scenario.algorithms.map(({ key }) => [key, algorithmDetails[key].name]), algorithmKey);
    selectAlgorithm();
    renderResults();
  }

  function setStatus(message, failure = false) {
    refs.status.hidden = !message;
    refs.status.textContent = message;
    refs.status.dataset.tone = failure ? 'error' : '';
    buttons.retry.hidden = !failure;
  }

  function showTrace() {
    if (catalog) {
      requestAnimationFrame(drawGraph);
      return;
    }
    if (loading) return loading;
    setStatus('탐색 실험을 불러오는 중입니다.');
    loading = fetch('/api/search-demo').then(async (response) => {
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.scenarios?.length) throw new Error(data.error || '탐색 실험을 불러오지 못했습니다.');
      catalog = data;
      setOptions(refs.scenario, data.scenarios.map(({ id, label }) => [id, label]), data.defaultScenario);
      refs.scenario.disabled = refs.algorithm.disabled = refs.content.hidden = false;
      selectScenario();
      setStatus('');
    }).catch((error) => {
      catalog = undefined;
      setStatus(error.message, true);
    }).finally(() => { loading = undefined; });
    return loading;
  }

  function show() {
    if (guideView === 'trace') return showTrace();
  }

  function selectGuide(view) {
    if (guideView !== view) {
      stopPlayback();
      guideView = view;
      for (const button of guideButtons) button.setAttribute('aria-pressed', String(button.dataset.guideView === view));
      for (const [name, pane] of Object.entries(guides)) pane.hidden = name !== view;
    }
    return show();
  }

  function openChargeGuide() {
    selectGuide('charge');
    const heading = refs.chargeGuide.querySelector('h2');
    heading.tabIndex = -1;
    heading.focus();
  }

  async function openIncrementalTrace() {
    await selectGuide('trace');
    if (!catalog || root.hidden || guideView !== 'trace') return;
    const demoScenario = catalog.scenarios.find(({ id }) => id === 'short-charging-wait') ?? scenario;
    if (!demoScenario.algorithms.some(({ key }) => key === 'incremental-astar')) {
      setStatus('증분 충전 기록을 보려면 최신 서버에서 시연을 열어 주세요.');
      return;
    }
    refs.scenario.value = demoScenario.id;
    selectScenario('incremental-astar');
    showMapView(false);
    const withWait = algorithm.trace.findIndex((event) => event.action === 'charge-start' && event.charge.waitSeconds > 0);
    const first = withWait >= 0 ? withWait : nextChargeIndex();
    setStep(first + 1);
    refs.stateTitle.focus();
  }

  for (const button of guideButtons) button.addEventListener('click', () => selectGuide(button.dataset.guideView));

  refs.scenario.addEventListener('change', () => selectScenario());
  refs.algorithm.addEventListener('change', selectAlgorithm);
  refs.slider.addEventListener('input', () => { stopPlayback(); setStep(refs.slider.valueAsNumber); });
  refs.historyDetails.addEventListener('toggle', highlightHistory);
  refs.history.addEventListener('click', (event) => {
    const button = event.target.closest('button[data-step]');
    if (!button) return;
    stopPlayback();
    setStep(Number(button.dataset.step));
  });
  buttons.retry.addEventListener('click', showTrace);
  buttons['show-route'].addEventListener('click', () => showMapView(true));
  buttons['show-exploration'].addEventListener('click', () => showMapView(false));
  buttons.reset.addEventListener('click', () => { stopPlayback(); setStep(0); });
  buttons.previous.addEventListener('click', () => { stopPlayback(); setStep(step - 1); });
  buttons.next.addEventListener('click', () => { stopPlayback(); setStep(step + 1); });
  buttons['next-charge'].addEventListener('click', () => {
    const next = nextChargeIndex();
    if (next < 0) return;
    stopPlayback();
    setStep(next + 1);
  });
  buttons.play.addEventListener('click', () => {
    if (timer) { stopPlayback(); return; }
    if (step >= algorithm.trace.length) setStep(0);
    buttons.play.textContent = '일시정지';
    timer = setInterval(() => { if (root.hidden) stopPlayback(); else setStep(step + 1); }, 460);
    setStep(step + 1);
  });
  new ResizeObserver(drawGraph).observe(refs.graph);
  return { show, hide: stopPlayback };
}
