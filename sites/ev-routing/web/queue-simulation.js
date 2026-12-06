import { mountQueueAutoplay } from './queue-autoplay.js';
import { canUpdateWait, keepPlan, pointOnPath, preparePath, replan } from './queue-route.js';
import { finishPair, queueRoads } from './queue-complete.js';
import { renderFinished, renderRunSettings, finishSummary } from './queue-finish-view.js';

const algorithmLabels = { dijkstra: '다익스트라', astar: '표준 A*', greedy: 'Greedy Best-First' };
const won = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 0 });
const decimal = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 2 });

function checkpoint(plan, initialSoc, progress) {
  const geometry = plan.geometry.slice(0, plan.stop.approachPointCount);
  const position = pointOnPath(preparePath(geometry), progress);
  if (!position.heading) return null;
  return {
    ...position,
    elapsed: plan.stop.approachSeconds * progress,
    socPercent: initialSoc + (plan.stop.arrivalSocPercent - initialSoc) * progress,
  };
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function resultCard(title, result, time, heading = 'h3') {
  const card = element('article', '', 'queue-result');
  card.append(element(heading, title));
  if (!result?.available) {
    card.append(element('p', result?.message || '이번 탐색 범위에서 경로를 찾지 못했습니다.'));
    return card;
  }

  card.append(element('p', result.stop?.name ?? '충전 없이 도착', 'queue-station'));
  const metrics = element('dl', '', 'queue-metrics');
  for (const [label, value] of [
    ['남은 총시간', time(result.totalSeconds)],
    ['예상 충전비', `${won.format(result.totalCostWon)}원`],
    ['충전 대기', time(result.waitSeconds)],
    ['충전량', `${decimal.format(result.stop?.energyKwh ?? 0)} kWh`],
  ]) {
    const group = element('div');
    group.append(element('dt', label), element('dd', value));
    metrics.append(group);
  }
  card.append(metrics);
  return card;
}

export function mountQueueSimulation(panel, { request, time, draw, showMap, showMapStatus, showNetworkWaits, baselineWaits }) {
  const get = (id) => panel.querySelector(`#queue-${id}`);
  const manual = get('manual');
  const form = get('form');
  const selector = get('plan');
  const progress = get('progress');
  const wait = get('wait');
  const results = get('results');
  const status = get('status');
  const submit = get('submit');
  const mapButton = get('show-map');
  let comparison;
  let plans = [];
  let pending;
  let point;
  let geometry;
  let cadence;
  let finishRequest;
  let completed;
  let english = false;
  const model = get('model');
  const safety = get('finish-safety');
  function resetFinish() {
    finishRequest?.abort();
    finishRequest = undefined;
    completed = undefined;
    get('finish-language').hidden = true;
    get('finish-status').textContent = '';
    get('finish-results').replaceChildren();
    get('finish-results').hidden = true;
    get('finish-inputs').hidden = true;
    get('finish-run').disabled = false;
  }
  get('finish-language').addEventListener('click', () => {
    english = !english;
    get('finish-language').textContent = english ? '한국어 결과' : 'English results';
    if (completed) {
      renderFinished(completed,get('finish-results'),{ english, element, time });
      renderRunSettings(completed,get('finish-inputs'),comparison.trip,{ english, element });
      get('finish-status').textContent = finishSummary(completed, { english, time });
    }
  });
  model.addEventListener('change', () => { autoplay.reset(); resetFinish(); updateMapButton(); });
  safety.addEventListener('change', resetFinish);
  get('finish-run').addEventListener('click', async () => {
    if (!comparison || finishRequest) return;
    const controller = new AbortController();
    const { signal } = controller;
    finishRequest = controller;
    const { scenario, trip } = comparison;
    const includeSafety = safety.checked;
    const output = get('finish-results');
    output.replaceChildren();
    output.hidden = true;
    get('finish-inputs').hidden = true;
    completed = undefined;
    get('finish-language').hidden = true;
    get('finish-run').disabled = true;
    const status = get('finish-status');
    status.textContent = includeSafety ? '출발 계획과 대체 충전소로 갈 수 있는 도로를 확인하고 있습니다.' : '두 차의 출발 경로를 계산하고 있습니다.';
    try {
      const result = await finishPair(trip, scenario, model.value, { request, signal, safety: includeSafety, roads: queueRoads(request, signal),
        update: ({ elapsed }) => { if (!signal.aborted) status.textContent = `주행 정책 비교 중 · 모의 경과 ${time(elapsed)}`; } });
      if (signal.aborted) return;
      if (!result.available) { status.textContent = '이 조건에서 출발할 수 있는 경로가 없습니다.'; return; }
      completed = result;
      get('finish-language').hidden = false;
      renderFinished(result,output,{ english, element, time });
      renderRunSettings(result,get('finish-inputs'),trip,{ english, element });
      status.textContent = finishSummary(result, { english, time });
    } catch (error) {
      if (!signal.aborted) status.textContent = error.message;
    } finally {
      if (finishRequest === controller) { finishRequest = undefined; get('finish-run').disabled = false; }
    }
  });
  const autoplay = mountQueueAutoplay(panel, {
    request, time, draw, showMap, showMapStatus, baselineWaits, resultCard,
    showNetworkWaits: (snapshot, label) => {
      if (!manual.open) showNetworkWaits(snapshot, label);
    },
  });

  function updateMapButton() {
    mapButton.hidden = !showMap || !(manual.open ? point : autoplay.active);
  }

  function message(text = '', error = false) {
    status.textContent = text;
    status.hidden = !text;
    status.dataset.tone = error ? 'error' : '';
  }

  function clearResult() {
    pending?.abort();
    pending = null;
    geometry = null;
    submit.disabled = false;
    results.hidden = true;
    results.replaceChildren();
    point = null;
    message();
    draw(null);
    updateMapButton();
  }

  function updateCheckpoint() {
    clearResult();
    const selected = plans[selector.selectedIndex];
    if (!manual.open || !selected || !canUpdateWait(selected.plan)) return;
    get('progress-value').value = `${progress.value}%`;
    const { plan } = selected;
    point = checkpoint(plan, comparison.trip.socPercent, progress.valueAsNumber / 100);
    submit.disabled = !point;
    if (!point) {
      get('state').textContent = '이 경로에서 주행 중 위치를 정할 수 없습니다.';
      return;
    }
    get('state').textContent = `${plan.stop.name} · 초기 대기 ${time(plan.waitSeconds)} · 출발 후 약 ${time(point.elapsed)} · 현재 잔량 약 ${decimal.format(point.socPercent)}%`;
    updateMapButton();
    draw(point.origin);
  }

  function selectPlan() {
    autoplay.reset();
    const selected = plans[selector.selectedIndex];
    manual.hidden = !selected || !canUpdateWait(selected.plan);
    form.hidden = manual.hidden;
    if (manual.hidden) manual.open = false;
    else wait.value = Math.round(selected.plan.waitSeconds / 60) + 15;
    updateCheckpoint();
  }

  selector.addEventListener('change', selectPlan);
  progress.addEventListener('input', updateCheckpoint);
  wait.addEventListener('input', updateCheckpoint);
  manual.addEventListener('toggle', () => {
    if (manual.open) {
      autoplay.pause();
      showMapStatus('');
      showNetworkWaits(null);
      updateCheckpoint();
    } else if (point) {
      clearResult();
      autoplay.restoreMap();
    }
    updateMapButton();
  });
  get('auto-start').addEventListener('click', () => {
    const selected = plans[selector.selectedIndex];
    if (!selected || !cadence) return;
    if (manual.open) {
      manual.open = false;
      clearResult();
    }
    autoplay.toggle(comparison, selected, cadence, model.value);
    updateMapButton();
  });
  get('auto-reset').addEventListener('click', () => {
    autoplay.reset();
    if (manual.open) updateCheckpoint();
    updateMapButton();
  });
  mapButton.addEventListener('click', () => {
    const view = manual.open && point ? { origin: point.origin, geometry } : autoplay.view;
    if (view) showMap?.(view.origin, view.geometry);
  });
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (pending || !point || !form.reportValidity()) return;
    const controller = new AbortController();
    const selected = plans[selector.selectedIndex];
    const { plan } = selected;
    const updated = wait.valueAsNumber * 60;
    const original = keepPlan(plan, point, updated);
    pending = controller;
    submit.disabled = true;
    results.hidden = true;
    geometry = null;
    draw(point.origin);
    message('현재 위치와 잔량으로 경로를 다시 계산하는 중입니다.');
    try {
      const waitOverrides = { [plan.stop.stationId]: updated };
      const revised = await replan(request, comparison, selected, point, { waitOverrides }, controller.signal);
      if (pending !== controller) return;
      results.replaceChildren(
        resultCard('기존 계획 유지', original, time),
        resultCard('대기 변경 후 재탐색', revised, time),
      );
      results.hidden = false;
      if (!revised.available) {
        message('대기시간을 수정한 기존 계획은 그대로 이어갈 수 있습니다.');
      } else {
        const current = revised.stop?.stationId === plan.stop.stationId;
        const change = original.totalSeconds - revised.totalSeconds;
        const timeChange = Math.abs(change) < 1 ? '남은 시간 비슷함' : `약 ${time(Math.abs(change))} ${change > 0 ? '단축' : '증가'}`;
        message(`${current ? '같은 충전소 선택' : revised.stop ? '충전소 변경' : '충전 없이 도착'} · ${timeChange}`);
      }
      geometry = revised.available ? revised.geometry : null;
      draw(point.origin, geometry);
    } catch (error) {
      if (pending === controller) message(error.message, true);
    } finally {
      if (pending === controller) {
        pending = null;
        submit.disabled = false;
      }
    }
  });

  return {
    setCadence(seconds) {
      cadence = Number.isSafeInteger(seconds) && seconds > 0 ? seconds : 0;
      get('auto-cadence').textContent = cadence ? `대기 갱신 주기 · ${cadence / 60}분` : '';
    },
    update(next) {
      resetFinish();
      comparison = next;
      plans = [];
      for (const [field, label] of [['algorithms', '시간 우선'], ['costAlgorithms', '충전비 우선']]) {
        for (const plan of next?.data[field] ?? []) {
          if (!plan.available || !plan.geometry?.length || !(plan.driveSeconds > 0 || plan.stop)) continue;
          plans.push({ plan, field, label: `${algorithmLabels[plan.key]} · ${label}` });
        }
      }
      panel.hidden = !Array.isArray(next?.data.costAlgorithms);
      get('plan-row').hidden = !plans.length;
      get('auto').hidden = !plans.length || !cadence;
      get('intro').textContent = cadence
        ? '같은 시드와 모의 시각에서는 충전소별 대기시간이 어느 경로에서도 같습니다. 충전소로 이동 중이면 현재 위치와 잔량으로 다시 탐색합니다.'
        : '경로에 충전소가 있으면 진행률과 대기시간을 지정해 재탐색할 수 있습니다.';
      selector.replaceChildren(...plans.map(({ label }) => element('option', label)));
      progress.value = 25;
      selectPlan();
    },
  };
}
