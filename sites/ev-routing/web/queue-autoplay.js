import { canUpdateWait, keepPlan, pointOnPath, preparePath, replan } from './queue-route.js';
import { arrivalWait } from './queue-complete.js';

const won = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 0 });
const soc = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 1 });
const clockLabel = (seconds) => `출발 후 ${seconds / 60}분`;

function phases(plan, currentSoc) {
  const stop = plan.stop;
  if (!stop) {
    if (plan.driveSeconds <= 0) return [];
    return [{
      label: '목적지로 주행 중', seconds: plan.driveSeconds,
      path: preparePath(plan.geometry), startSoc: currentSoc, endSoc: plan.arrivalSocPercent,
    }];
  }
  const approach = plan.geometry.slice(0, stop.approachPointCount);
  const onward = plan.geometry.slice(stop.approachPointCount - 1);
  const station = preparePath([approach.at(-1)]);
  return [
    { label: '충전소로 주행 중', seconds: stop.approachSeconds, path: preparePath(approach), startSoc: currentSoc, endSoc: stop.arrivalSocPercent, approach: true },
    { label: '충전 대기 중', seconds: plan.waitSeconds, path: station, startSoc: stop.arrivalSocPercent, endSoc: stop.arrivalSocPercent },
    { label: '충전 중', seconds: plan.chargeSeconds, path: station, startSoc: stop.arrivalSocPercent, endSoc: stop.departureSocPercent },
    { label: '목적지로 주행 중', seconds: plan.driveSeconds - stop.approachSeconds, path: preparePath(onward), startSoc: stop.departureSocPercent, endSoc: plan.arrivalSocPercent },
  ].filter(({ seconds }) => seconds > 0);
}

function preferRevised(field, current, revised) {
  if (!revised?.available) return false;
  if (field === 'costAlgorithms' && revised.totalCostWon !== current.totalCostWon) {
    return revised.totalCostWon < current.totalCostWon;
  }
  return revised.totalSeconds < current.totalSeconds;
}

export function mountQueueAutoplay(panel, { request, time, draw, showMap, showMapStatus, showNetworkWaits, baselineWaits, resultCard }) {
  const get = (id) => panel.querySelector(`#queue-auto-${id}`);
  const start = get('start');
  const reset = get('reset');
  const status = get('status');
  const display = get('progress');
  const meter = get('meter');
  const log = get('log');
  const networkTime = panel.querySelector('#queue-network-time');
  const networkChange = panel.querySelector('#queue-network-change');
  const initialProgress = display.textContent.trim();
  let journey;
  let frame;
  let lastFrame;

  function updateButtons() {
    start.disabled = Boolean(journey?.pending);
    start.textContent = journey?.finished ? '다시 주행' : journey?.paused ? '계속 주행' : journey ? '일시정지' : '자동 주행 시작';
    reset.disabled = !journey;
  }

  function cancelFrame() {
    if (frame !== undefined) cancelAnimationFrame(frame);
    frame = undefined;
    lastFrame = undefined;
  }

  function message(text) {
    status.hidden = !text;
    status.textContent = text;
  }

  function publishNetwork(snapshot, elapsed, changed = null) {
    const label = clockLabel(elapsed);
    networkTime.textContent = `대기 기준 · ${label}`;
    networkChange.hidden = !snapshot?.queueEpoch;
    if (!networkChange.hidden) {
      const changeLabel = changed === null ? '' : ` · ${changed}곳 대기 변경`;
      networkChange.textContent = `${label} · 전체 ${Object.keys(snapshot.waits).length}곳 갱신${changeLabel}`;
    }
    showNetworkWaits(snapshot, label);
  }

  function setPlan(plan, startSoc) {
    journey.plan = plan;
    journey.phases = phases(plan, startSoc);
    journey.index = 0;
    journey.progress = 0;
    journey.phaseElapsed = 0;
  }

  function updateView(point, label) {
    const { plan, phaseElapsed, elapsedBeforePlan, revised } = journey;
    const remaining = Math.max(0, plan.totalSeconds - phaseElapsed - point.elapsed);
    const elapsed = elapsedBeforePlan + phaseElapsed + point.elapsed;
    const activeStop = plan.stop && label.startsWith('충전') ? ` · ${plan.stop.name}` : '';
    const headline = `${label}${activeStop} · 남은 ${time(remaining)} · 예상 충전비 ${won.format(plan.totalCostWon)}원`;
    const caption = `모의 경과 ${time(elapsed)} · 현재 잔량 ${soc.format(point.socPercent)}%`;
    const text = `${headline} · ${caption}`;
    if (display.textContent !== text) display.textContent = text;
    meter.value = elapsed + remaining > 0 ? elapsed / (elapsed + remaining) * 100 : 100;
    journey.location = point.origin;
    draw(point.origin, plan.geometry, { vehicle: true, revised, follow: !journey.paused });
    showMapStatus(headline);
  }

  function finish() {
    cancelFrame();
    journey.finished = true;
    const { lat, lon } = journey.location;
    updateView({ origin: { lat, lon }, elapsed: Math.max(0, journey.plan.totalSeconds - journey.phaseElapsed), socPercent: journey.plan.arrivalSocPercent }, '목적지 도착');
    message(log.hidden ? '목적지에 도착했습니다.' : '목적지에 도착했습니다. 아래에서 재탐색 기록을 확인할 수 있습니다.');
    updateButtons();
  }

  function recordEvent(station, oldWait, newWait, latest, current, revised, adopted) {
    const item = document.createElement('li');
    item.className = 'queue-event';
    const heading = document.createElement('h3');
    heading.textContent = `${clockLabel(latest)} · ${station}`;
    const summary = document.createElement('p');
    summary.textContent = `예상 대기 ${time(oldWait)} → ${time(newWait)}`;
    const results = document.createElement('div');
    results.className = 'queue-results';
    results.append(resultCard('기존 계획 유지', current, time, 'h4'), resultCard('대기 변경 후 재탐색', revised, time, 'h4'));

    const outcome = document.createElement('p');
    outcome.className = 'queue-event-summary';
    if (adopted) {
      const stationChange = revised.stop?.stationId !== current.stop.stationId;
      const selectedName = stationChange ? revised.stop?.name ?? '충전 없이 도착' : '같은 충전소로 재탐색 경로 적용';
      const describe = (before, after, format) => {
        const change = Math.round(after) - Math.round(before);
        return change === 0 ? '변화 없음' : `${format(Math.abs(change))} ${change < 0 ? '감소' : '증가'}`;
      };
      const timeChange = describe(current.totalSeconds, revised.totalSeconds, time);
      const costChange = describe(current.totalCostWon, revised.totalCostWon, (value) => `${won.format(value)}원`);
      outcome.textContent = `${selectedName} · 남은 시간 ${timeChange} · 충전비 ${costChange}`;
    } else {
      outcome.textContent = revised?.available ? '선택한 기준에서 기존 계획을 유지합니다.' : '이 탐색 범위에서 새 경로를 확보하지 못해 기존 계획으로 진행합니다.';
    }
    item.append(heading, summary, results, outcome);
    log.prepend(item);
    log.hidden = false;
    return outcome.textContent;
  }

  async function updateNetwork(point, phase, epoch, elapsed) {
    const active = journey;
    const controller = new AbortController();
    active.pending = controller;
    updateButtons();

    const at = clockLabel(elapsed);
    let snapshot;
    try {
      snapshot = await request(`/api/waits?seed=${active.comparison.scenario}&queueEpoch=${epoch}&queueModel=${active.model}`, { signal: controller.signal });
      if (snapshot.queueEpoch !== epoch || !snapshot.waits) throw new Error('갱신된 대기시간을 확인할 수 없습니다.');
    } catch {
      if (journey !== active) return;
      active.pending = undefined;
      active.paused = true;
      message(`${at}의 대기시간을 받지 못했습니다. 계속 주행을 누르면 다시 시도합니다.`);
      showMapStatus(`${at} · 대기 갱신 재시도 필요`);
      updateButtons();
      return;
    }
    if (journey !== active) return;

    const changed = Object.keys(active.waits).length ? Object.entries(snapshot.waits)
      .reduce((count, [id, value]) => count + Number(active.waits[id] !== value), 0) : null;
    active.waits = snapshot.waits;
    active.epoch = epoch;
    publishNetwork(snapshot, elapsed, changed);

    const plan = active.plan;
    if (!phase.approach || !point.heading || !canUpdateWait(plan)) {
      active.pending = undefined;
      updateButtons();
      if (!active.paused) frame = requestAnimationFrame(animate);
      return;
    }

    const updated = snapshot.waits[plan.stop.stationId] ?? plan.waitSeconds;
    const current = keepPlan(plan, point, updated);
    const station = plan.stop.name;
    message(`${at} · 모든 충전소의 새 대기시간으로 재탐색 중`);
    showMapStatus(`${at} · 재탐색 중`);
    let revised;
    try {
      revised = await replan(request, active.comparison, active.selection, point, { queueEpoch: epoch, queueModel: active.model }, controller.signal);
    } catch (error) {
      revised = { available: false, message: error.message };
    }
    if (journey !== active) return;

    const adopted = preferRevised(active.selection.field, current, revised);
    const outcome = recordEvent(station, plan.waitSeconds, updated, elapsed, current, revised, adopted);
    active.pending = undefined;
    active.elapsedBeforePlan = elapsed;
    active.revised ||= adopted;
    setPlan(adopted ? revised : current, point.socPercent);
    message(outcome);
    updateButtons();
    if (!active.paused) frame = requestAnimationFrame(animate);
  }

  function animate(now) {
    frame = undefined;
    const { phases: routes, index, epoch, interval, elapsedBeforePlan, phaseElapsed } = journey;
    const phase = routes[index];
    if (!phase) {
      finish();
      return;
    }
    const duration = Math.max(3500, Math.min(11500, phase.seconds * 12));
    const nextEpoch = epoch + 1;
    const tick = nextEpoch * interval;
    const phaseStart = elapsedBeforePlan + phaseElapsed;
    const secondsToTick = tick - phaseStart;
    const eventAt = secondsToTick <= phase.seconds ? Math.max(0, secondsToTick / phase.seconds) : undefined;
    journey.progress = Math.min(eventAt ?? 1, journey.progress + Math.min(100, now - (lastFrame ?? now)) / duration);
    lastFrame = now;
    const progress = journey.progress;
    const point = {
      ...pointOnPath(phase.path, progress),
      elapsed: phase.seconds * progress,
      socPercent: phase.startSoc + (phase.endSoc - phase.startSoc) * progress,
    };
    updateView(point, phase.label);
    if (progress === eventAt) {
      lastFrame = undefined;
      void updateNetwork(point, phase, nextEpoch, tick);
      return;
    }
    if (progress === 1) {
      if (phase.approach && journey.plan.stop) {
        const arrival = phaseStart + phase.seconds;
        const id = journey.plan.stop.stationId;
        // Use the queue at the time of arrival. Once the car joins, later
        // vehicles and subsequent station updates cannot push it backwards.
        const snapshot = { queueEpoch: journey.epoch, waits: journey.waits };
        if (snapshot.waits[id] !== undefined) {
          const wait = arrivalWait(snapshot, id, arrival, journey.model);
          const plan = journey.plan;
          journey.plan = { ...plan, totalSeconds: plan.totalSeconds - plan.waitSeconds + wait,
            waitSeconds: wait, stop: { ...plan.stop, waitSeconds: wait } };
          journey.phases = phases(journey.plan, phase.startSoc);
        }
      }
      journey.phaseElapsed += phase.seconds;
      journey.index += 1;
      journey.progress = 0;
      lastFrame = undefined;
    }
    frame = requestAnimationFrame(animate);
  }

  function resetDrive() {
    cancelFrame();
    journey?.pending?.abort();
    journey = undefined;
    log.hidden = true;
    log.replaceChildren();
    meter.value = 0;
    display.textContent = initialProgress;
    message('');
    updateButtons();
    draw(null);
    showMapStatus('');
    publishNetwork(null, 0);
  }

  function pause() {
    if (!journey || journey.paused || journey.finished) return;
    cancelFrame();
    journey.paused = true;
    message('자동 주행을 일시정지했습니다.');
    showMapStatus('자동 주행 일시정지');
    updateButtons();
  }

  return {
    toggle(comparison, selection, interval, model) {
      if (journey?.pending) return;
      if (journey && !journey.finished) {
        if (!journey.paused) {
          pause();
          return;
        }
        lastFrame = undefined;
        journey.paused = false;
        message('자동 주행을 계속합니다.');
      } else {
        resetDrive();
        const [lat, lon] = selection.plan.geometry[0];
        const waits = { ...baselineWaits() };
        if (selection.plan.stop) waits[selection.plan.stop.stationId] = selection.plan.waitSeconds;
        journey = { comparison, selection, interval, model, epoch: 0, elapsedBeforePlan: 0, waits, location: { lat, lon } };
        setPlan(selection.plan, comparison.trip.socPercent);
        publishNetwork({ waits, queueEpoch: 0 }, 0);
        const visiblePath = journey.phases[0]?.path.coordinates;
        message('자동 주행을 시작했습니다.');
        showMap?.(journey.location, visiblePath);
      }
      updateButtons();
      frame = requestAnimationFrame(animate);
    },
    pause, reset: resetDrive,
    restoreMap() {
      if (!journey) return;
      showNetworkWaits({ waits: journey.waits, queueEpoch: journey.epoch }, clockLabel(journey.epoch * journey.interval));
      draw(journey.location, journey.plan.geometry, { vehicle: true, revised: journey.revised });
      showMapStatus(journey.finished ? '목적지 도착' : '자동 주행 일시정지');
    },
    get active() { return Boolean(journey); },
    get view() { return journey ? { origin: journey.location, geometry: journey.plan.geometry } : null; },
  };
}
