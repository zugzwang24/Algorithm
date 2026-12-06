const knownNames = {
  '283': 'National Museum of Modern and Contemporary Art, Seoul',
  '4931': 'Seoul Western District Prosecutors’ Office',
  '3084': 'National Museum of Korea',
  '3983': 'Busan Port International Passenger Terminal',
  '3028': 'Gocheok Sky Dome',
  '4457': 'Cheongju International Airport',
};
const won = new Intl.NumberFormat('ko-KR', { maximumFractionDigits:0 });
const placeNames = { '서울역':'Seoul Station','고척스카이돔':'Gocheok Sky Dome','부산역':'Busan Station',
  '해운대역':'Haeundae Station','대전역':'Daejeon Station','청주국제공항':'Cheongju International Airport' };
const num = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 2 });

function duration(seconds, english, time) {
  if (!english) return time(seconds);
  const whole = Math.round(seconds);
  return `${Math.floor(whole / 60)} min ${whole % 60} s`;
}

export function finishSummary(result, { english, time }) {
  if (result.guarded?.available === false) return english
    ? `Seed ${result.seed}. No feasible plan was confirmed for the reserve-aware policy. The other two results are shown below.`
    : `시드 ${result.seed}. 잔량 고려 정책에서 갈 수 있는 경로를 확인하지 못했습니다. 다른 두 정책의 결과를 아래에 표시합니다.`;
  const gap = Math.round(result.guarded ? result.guardedDelta.savedSecondsVsReplan : result.savedSeconds);
  const what = result.guarded
    ? (english ? 'The reserve-aware car vs. ordinary replanning' : '잔량 고려 차량은 일반 재탐색 차량보다')
    : (english ? 'Ordinary replanning vs. the departure plan' : '일반 재탐색 차량은 출발 계획을 유지한 차량보다');
  const elapsed = duration(Math.abs(gap), english, time);
  if (english) return `Seed ${result.seed}. ${what} — ${gap === 0 ? 'same arrival time' : `${elapsed} ${gap > 0 ? 'earlier' : 'later'}`}.`;
  if (!gap) return `시드 ${result.seed}. ${result.guarded ? '잔량 고려와 일반 재탐색' : '일반 재탐색과 출발 계획 유지'} 차량이 같은 시간에 도착했습니다.`;
  return `시드 ${result.seed}. ${what} ${elapsed} ${gap > 0 ? '일찍' : '늦게'} 도착했습니다.`;
}

const decisionReasons = {
  initial_direct: ['충전 없이 목적지까지 갈 수 있습니다.', 'The car can reach the destination without charging.'],
  initial_backup: ['이 충전소에서 출발해 다른 충전소까지 갈 배터리가 남는 경로를 골랐습니다.', 'The first stop leaves a verified route to another charger.'],
  initial_reserve: ['도착 여유는 확보했습니다. 이 충전소에서 충전 없이 갈 수 있는 다른 곳은 확인하지 못했습니다.', 'The plan meets the arrival reserve. A second charger was not confirmed.'],
  initial_low: ['5% 도착 여유를 확인한 경로가 없어 남길 수 있는 잔량이 가장 큰 후보를 골랐습니다.', 'No candidate met the arrival reserve. The car chose the one with the most charge left at arrival.'],
  safety_upgrade: ['더 많은 선택지를 남기거나 도착 여유를 확보할 수 있는 경로를 골랐습니다.', 'The new plan improves the reserve or provides a verified backup.'],
  switch_gain: ['같은 잔량 조건에서 경로를 바꿔 절약할 것으로 예상되는 시간이 변경 기준을 충족했습니다.', 'The new stop met the time-saving threshold at the same reserve level.'],
  same_station_improvement: ['같은 충전소로 가는 경로를 조정했습니다.', 'The route improved while keeping the same charging stop.'],
  hold_no_better: ['현재 선택보다 유리한 경로를 확인하지 못해 기존 계획을 유지했습니다.', 'The car kept its plan because it did not find a better option.'],
  hold_margin: ['다른 충전소로 바꿔 절약할 예상시간이 기준에 못 미쳐 기존 계획을 유지했습니다.', 'The projected gain was too small to justify changing stations.'],
  hold_no_backup: ['도착 여유나 대체 충전소가 더 나은 경로를 확인하지 못해 기존 계획을 유지했습니다.', 'The car stayed on course because switching did not improve its reserve or backup options.'],
};

function policyNotes(guarded, { english, element, time }) {
  const { safety } = guarded;
  const text = (ko, en) => english ? en : ko;
  const block = element('section', '', 'queue-safety-notes');
  block.append(element('h4', text('왜 이 충전소를 선택했나요?', 'Why did the car choose this plan?')));
  const margin = safety.switchMarginSeconds / 60;
  block.append(element('p', text(
    `모형에서는 충전소 도착 여유를 ${safety.reservePercent}%로 둡니다. 대체 충전소가 확인된 두 계획 사이에서는 예상 이득이 ${margin}분 이상일 때 충전소를 바꿉니다.`,
    `This model uses a ${safety.reservePercent}% arrival reserve. Between two plans with verified backups, switching stations requires at least ${margin} minutes of projected savings.`
  )));
  const stages = element('div', '', 'queue-safety-stages');
  for (const [title, decision] of [
    [text('출발할 때', 'At departure'), safety.initial],
    [text('첫 충전소 도착 전의 계획', 'Plan before reaching the first stop'), safety.final],
  ]) {
    if (!decision) continue;
    const stage = element('div', '', 'queue-safety-stage');
    stage.dataset.tier = decision.tier;
    stage.append(element('h5', title));
    const station = (english && knownNames[decision.stationId]) || decision.stationName;
    stage.append(element('p', decision.tier === 'direct' ? text('목적지까지 직행', 'Drive directly to the destination') : station, 'queue-station'));
    if (decision.tier !== 'direct') {
      const soc = decision.stationArrivalSocPercent;
      const charge = Number.isFinite(soc) ? `${num.format(soc)}%` : text('미확인','Not confirmed');
      stage.append(element('p', text(`충전소 도착 예상 잔량 ${charge}`, `Estimated charge on arrival is ${charge}.`)));
      if (decision.tier === 'backup') {
        const backup = (english && knownNames[decision.backupStationId]) || decision.backupName || decision.backupStationId;
        const distance = Number.isFinite(decision.roadDistanceM) ? ` (${num.format(decision.roadDistanceM / 1000)} km)` : '';
        stage.append(element('p', text(`충전 없이 ${backup}${distance}까지 가도 잔량 ${safety.reservePercent}% 이상을 남깁니다.`, `The car can reach ${backup}${distance} without charging and still keep a ${safety.reservePercent}% reserve.`)));
      } else {
        stage.append(element('p', text('대체 충전소까지 갈 수 있는 경로 미확인', 'No route to a backup charger was confirmed.'), 'queue-safety-warning'));
        if (decision.tier === 'low') stage.append(element('p', text(`보수적으로 계산한 도착 잔량으로는 ${safety.reservePercent}%의 여유를 확인할 수 없습니다.`, `A conservative charge estimate could not confirm the ${safety.reservePercent}% arrival reserve.`), 'queue-safety-warning'));
      }
    }
    const reason = decisionReasons[decision.reason];
    if (reason) stage.append(element('p', text(...reason), 'queue-safety-reason'));
    stages.append(stage);
  }
  block.append(stages);
  if (guarded.checks === 0 && safety.final?.tier !== 'direct') block.append(element('p', text(
    '첫 충전소로 이동하는 동안 새 경로를 비교한 횟수는 0회입니다. 출발 시 계획을 유지한 채 첫 충전소에 도착했습니다.',
    'The car reached its first stop without reassessing the route on the way there.'
  ), 'comparison-note'));
  const atStop = guarded.arrivalDecision;
  if (atStop) {
    const arrival = element('div', '', 'queue-arrival-decision');
    arrival.append(element('h5',text('첫 충전소 도착 후, 줄을 서기 전', 'At the first stop, before joining the queue')));
    arrival.append(element('p', text(
      `${atStop.fromName} 도착 시 모의 대기 ${duration(atStop.initialWaitSeconds, english, time)}`,
      `The simulated wait on arrival at ${atStop.fromName} was ${duration(atStop.initialWaitSeconds, english, time)}.`)));
    const reasons = {
      no_backup: text('남은 잔량으로 갈 수 있다고 확인한 대체 충전소가 없어, 이곳의 대기를 선택했습니다.', 'The car stayed because no backup charger had been confirmed within range.'),
      no_queue: text('도착 시 대기가 없어 이곳에서 바로 충전을 시작했습니다.', 'There was no wait, so the car charged here.'),
      insufficient_gain: text('우회 주행과 대기, 충전까지 합친 시간 이득이 변경 기준에 못 미쳐 이곳에서 기다렸습니다.', 'The detour did not save enough time after driving, waiting and charging, so the car stayed.'),
      escape_unconfirmed: text('현재 잔량으로 다른 충전소를 거쳐 목적지까지 갈 계획을 확인하지 못해 이곳에서 기다렸습니다.', 'A complete trip via another charger could not be confirmed at this charge level, so the car stayed.'),
      verified_gain: text(`충전하기 전에 ${atStop.toName}로 이동했습니다. 그곳을 거쳐 목적지까지 갈 수 있고 예상시간도 줄어드는 것을 확인했습니다.`, `Before charging, the car left for ${atStop.toName}. A full route via that charger and a sufficient time saving were confirmed.`),
    };
    arrival.append(element('p', reasons[atStop.reason] || (atStop.action === 'switched' ? text('대체 충전소로 이동했습니다.', 'The car left for the backup.') : text('이곳에서 기다렸습니다.', 'The car stayed.'))));
    if (Number.isFinite(atStop.estimatedSavingSeconds)) {
      const gain = Math.round(atStop.estimatedSavingSeconds);
      const amount = duration(Math.abs(gain), english, time);
      arrival.append(element('p', gain === 0 ? text('당시 두 계획의 예상 도착시간은 같았습니다.', 'Both plans had the same projected arrival time.') : text(
        `당시 예측으로는 우회하면 목적지에 ${amount} ${gain > 0 ? '일찍' : '늦게'} 도착합니다.`,
        `At the time, a detour was projected to arrive ${amount} ${gain > 0 ? 'earlier' : 'later'}.`)));
    }
    block.append(arrival);
  }
  if (guarded.events?.length) {
    const changes = element('details', '', 'queue-safety-events');
    changes.append(element('summary', text('주행 중 적용한 경로 변경 보기', 'Route changes applied while driving')));
    const list = element('ol');
    for (const event of guarded.events) {
      const before = (english && knownNames[event.from]) || event.fromName || event.from;
      const after = (english && knownNames[event.to]) || event.toName || event.to || text('목적지 직행', 'Direct to destination');
      list.append(element('li', `${duration(event.clockSeconds, english, time)}   ${before} → ${after}`));
    }
    changes.append(list);
    block.append(changes);
  }
  block.append(element('p', text('대체 경로는 지도상 도로와 예상 잔량으로 확인합니다. 해당 충전기의 실제 개방·고장·대기 상태는 확인하지 않습니다.', 'Backup reachability uses mapped roads and estimated charge. On-site access, faults and actual waits have not been verified.'), 'comparison-note'));
  return block;
}

export function renderRunSettings(result, output, trip, {english,element}) {
  const name = p => (english && (p.englishLabel || placeNames[p.label])) || p.label || `${p.lat.toFixed(4)}, ${p.lon.toFixed(4)}`;
  const vehicle = trip.vehicleProfile === 'ray-ev' ? (english ? 'Kia Ray EV' : '기아 레이 EV') : (english ? 'Custom EV' : '사용자 차량');
  const mode = result.model === 'persistent' ? (english ? 'Persistent queue' : '누적 대기열') : (english ? 'Independent draws' : '독립 추첨');
  const values = [
    [english?'Origin':'출발지',name(trip.origin)],[english?'Destination':'도착지',name(trip.destination)],
    [english?'Vehicle':'차량',vehicle],[english?'Battery':'배터리 용량',`${trip.batteryKwh} kWh`],
    [english?'Starting charge':'출발 잔량',`${trip.socPercent}%`],[english?'Queue model':'대기 모형',mode],
    [english?'Seed':'시드',String(result.seed)],
  ];
  const details = element('dl');
  for(const [title, value] of values) {
    const item = element('div'); item.append(element('dt',title),element('dd',value)); details.append(item);
  }
  output.replaceChildren(element('h4',english?'Shared trip settings':'차량별 공통 주행 조건'),details);
  output.hidden=false;
}

export function renderFinished(result, output, { english, element, time }) {
  const elapsed = v => duration(v, english, time);
  output.replaceChildren();
  output.classList.toggle('queue-with-safety', Boolean(result.guarded));
  const policies = [[english?'Keep the departure plan':'출발 계획 유지', result.hold],
    [english?'Replan while driving':'일반 재탐색', result.replan]];
  if (result.guarded) policies.push([english?'Replan with battery reserve':'잔량 고려 재탐색', result.guarded]);
  for (const [label, row] of policies) {
    const card = element('article', '', 'queue-result');
    if (row.available === false) {
      card.append(element('h4', label), element('p', english ? 'No feasible route was confirmed.' : '이 조건에서 갈 수 있는 경로를 확인하지 못했습니다.', 'queue-safety-warning'));
      output.append(card);
      continue;
    }
    const name = (english && knownNames[row.stationId]) || row.station || (english ? 'No charging stop' : '충전 없이 도착');
    const station = row === result.guarded && row.stationId != null
      ? (english ? `Charged at ${name}` : `충전한 곳  ${name}`) : name;
    card.append(element('h4',label),element('p',station,'queue-station'));
    const details = element('dl','','queue-metrics');
    const metrics = [
      [english?'Departure to destination':'출발부터 도착까지',elapsed(row.totalSeconds)],
      [english?'Charging bill':'충전비',english?`KRW ${won.format(row.costWon)}`:`${won.format(row.costWon)}원`],
      [english?'Wait on arrival':'충전소 도착 시 대기',elapsed(row.waitSeconds)],
      [english?'Station changes':'충전소 변경',english?String(row.diversions):`${row.diversions}회`],
    ];
    for (const [key,value] of metrics) {
      const item = element('div'); item.append(element('dt',key),element('dd',value)); details.append(item);
    }
    card.append(details);
    output.append(card);
  }
  if (result.guarded?.safety) output.append(policyNotes(result.guarded, { english, element, time }));
  output.hidden = false;
}
