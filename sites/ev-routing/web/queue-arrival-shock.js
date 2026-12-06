function duration(seconds) {
  const total = Math.round(Math.abs(seconds));
  return `${Math.floor(total / 60)}분 ${total % 60}초`;
}
export function shockPresentation(row) {
  const reason = {
    no_backup:'남은 잔량으로 다른 충전소에 여유 5%를 남겨 도착할 경로를 확인하지 못했습니다.',
    no_queue:'도착했을 때 대기가 없어 바로 충전을 시작했습니다.',
    insufficient_gain:'우회 경로는 있지만 예상 도착시간이 변경 기준인 3분 이상 단축되지 않았습니다.',
    escape_unconfirmed:'다른 충전소를 거쳐 목적지까지 가는 경로를 확인하지 못했습니다.',
    verified_gain:'다른 충전소에서도 잔량을 5% 이상 남길 수 있었고, 우회 시 예상 이득이 3분 이상이었습니다.',
  };
  const moved = row.decision.action === 'switched';
  const change = Math.round(row.savedSeconds);
  return {
    soc: `출발 ${row.startSocPercent}% → 첫 충전소 도착 ${Math.floor(row.primaryArrivalSocPercent * 100) / 100}%`,
    action: moved ? `${row.actualChargedAt}로 우회` : row.decision.reason === 'no_queue' ? '첫 충전소에서 바로 충전' : '첫 충전소에서 대기',
    reason: reason[row.decision.reason] || '해당 여정에서 기록된 선택입니다.',
    held: duration(row.heldSeconds), guarded: duration(row.guardedSeconds),
    change: change === 0 ? '도착시간 같음' : `${duration(change)} ${change > 0 ? '일찍 도착' : '늦게 도착'}`,
  };
}

export async function mountArrivalShock(section, request = fetch) {
  const select = section.querySelector('#queue-shock-case');
  const output = section.querySelector('#queue-shock-output');
  const status = section.querySelector('#queue-shock-status');
  const el = (tag, value='', className='') => {
    const node = document.createElement(tag); node.textContent = value;
    if (className) node.className = className;
    return node;
  };
  try {
    const response = await request('/api/queue/arrival-shock');
    if (!response.ok) throw Error('대기 변화 사례를 불러오지 못했습니다.');
    const { results } = await response.json();
    const cases = [...select.options].map(option=>option.value);
    const levels = new Set(Array.isArray(results) ? results.map(row=>row.startSocPercent) : []);
    if (levels.size < 2 || results.length !== cases.length * levels.size || cases.some(value => {
      const rows = results.filter(row => row.caseName === value);
      return rows.length !== levels.size || new Set(rows.map(row=>row.startSocPercent)).size !== levels.size ||
        rows.some(row => !['stayed','switched'].includes(row.decision?.action) ||
          [row.heldSeconds,row.guardedSeconds,row.savedSeconds,row.primaryArrivalSocPercent,row.startSocPercent]
            .some(n=>!Number.isFinite(n)));
    })) throw Error('저장된 대기 조건별 결과를 확인하지 못했습니다.');
    function render() {
      const rows = results.filter(row => row.caseName === select.value).sort((a,b)=>a.startSocPercent-b.startSocPercent);
      const [primary] = rows;
      status.textContent = `첫 충전소는 ${primary.firstStop}입니다. 도착 시 이곳은 ${primary.waitAtPrimaryMinutes}분, 다른 충전소는 ${primary.waitAtOtherSitesMinutes}분 대기로 설정했습니다.`;
      const witnessed = rows.find(row=>row.witness?.tier==='backup' && Number.isFinite(row.witness.requiredSocPercent))?.witness;
      if (witnessed) status.textContent += ` 여기서 ${witnessed.backupName}까지 가서 잔량 5%를 남기려면 출발할 때 약 ${witnessed.requiredSocPercent.toFixed(2)}%가 필요합니다.`;
      output.replaceChildren();
      for (const row of rows) {
        const info = shockPresentation(row);
        const card = el('article', '', 'queue-shock-card');
        card.append(el('h3',info.soc), el('p', info.action, 'queue-shock-action'), el('p',info.reason));
        const times = el('dl', '', 'queue-metrics');
        for (const [name, value] of [['첫 충전소 유지',info.held],['잔량 고려 정책',info.guarded]]) {
          const group = el('div');group.append(el('dt',name),el('dd',value));times.append(group);
        }
        card.append(times,el('p',info.change,'queue-shock-delta')); output.append(card);
      }
      output.hidden = false;
    }
    render(); select.disabled = false; select.addEventListener('change',render);
  } catch (error) { status.textContent = error.message; }
}

if (typeof document !== 'undefined') {
  const section = document.getElementById('queue-arrival-shock');
  if (section) mountArrivalShock(section);
}
