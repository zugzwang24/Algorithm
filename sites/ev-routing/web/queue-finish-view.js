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
  output.replaceChildren(element('h4',english?'Inputs for both vehicles':'두 차량의 공통 입력'),details);
  output.hidden=false;
}

export function renderFinished(result, output, { english, element, time }) {
  const elapsed = (v) => {
    if (!english) return time(v);
    const seconds = Math.round(v);
    return `${Math.floor(seconds/60)} min ${seconds%60} s`;
  };
  output.replaceChildren();
  for (const [label, row] of [[english?'Keep the departure plan':'출발 계획 유지', result.hold],
    [english?'Replan while driving':'주행 중 재탐색', result.replan]]) {
    const name = (english && knownNames[row.stationId]) || row.station || (english ? 'No charging stop' : '충전 없이 도착');
    const card = element('article', '', 'queue-result');
    card.append(element('h4',label),element('p',name,'queue-station'));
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
  output.hidden = false;
}
