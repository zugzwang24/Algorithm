const byId = id => document.getElementById(id);
const fields = ['journey', 'soc', 'reserve', 'curve', 'step', 'seed'];
const methodNames = {dijkstra:'다익스트라', astar:'표준 A*', 'incremental-astar':'증분 충전 A*', greedy:'Greedy Best-First'};
const submitButton = document.querySelector('#model-form button');
function textElement(tag, value) {
  const node = document.createElement(tag);
  node.textContent = value;
  return node;
}
function duration(seconds) {
  const value = Math.round(seconds);
  return `${Math.floor(value / 3600)}시간 ${Math.floor(value % 3600 / 60)}분 ${value % 60}초`;
}
async function getData(query = '') {
  const response = await fetch('/api/research/landmarks' + query);
  const json = await response.json();
  if (!response.ok) throw new Error(json.error || '여정을 계산하지 못했습니다.');
  return json;
}
function render(data) {
  const rows = [], plans = [];
  for (const result of data.results) {
    const name = methodNames[result.method];
    const {plan} = result;
    const row = document.createElement('tr');
    const fields = [name, plan ? duration(plan.totalSeconds) : '도달 경로 없음', plan?.stops.length ?? '—',
      result.expanded.toLocaleString(), result.generated.toLocaleString(), result.milliseconds + ' ms'];
    row.append(...fields.map(value => textElement('td', value)));
    rows.push(row);
    const card = document.createElement('article');
    card.className = 'panel';
    card.append(textElement('h3', name));
    if (plan?.stops.length) {
      const list = document.createElement('ol');
      for (const stop of plan.stops) {
        const item = textElement('li', stop.name);
        item.append(textElement('small', `잔량 ${stop.arrivalSocPercent}% → ${stop.departureSocPercent}% · ${stop.energyKwh} kWh · 대기 ${Math.round(stop.waitSeconds / 60)}분`));
        list.append(item);
      }
      card.append(list);
    } else {
      card.append(textElement('p', plan ? '중간 충전 없이 도착' : '이 후보망과 배터리 조건에서 도착 가능한 계획이 없습니다.'));
    }
    plans.push(card);
  }
  byId('summary-body').replaceChildren(...rows);
  byId('plans').replaceChildren(...plans);
  byId('results').hidden = false;
}
let latest = 0;
async function compare() {
  const id = ++latest;
  const params = new URLSearchParams(fields.map(key => [key, byId(key).value]));
  byId('results').hidden = true;
  byId('progress').textContent = '경로를 계산하고 있습니다.';
  submitButton.disabled = true;
  try {
    const data = await getData('?' + params);
    if (id !== latest) return;
    render(data);
    const route = byId('journey').selectedOptions[0].textContent;
    byId('progress').textContent = `${route} · 출발 잔량 ${params.get('soc')}% · 후보 도로 구간 ${data.legs}개`;
    history.replaceState(null, '', '?' + params);
  } catch (error) {
    if (id === latest) byId('progress').textContent = error.message;
  } finally {
    if (id === latest) submitButton.disabled = false;
  }
}
const form = byId('model-form');
form.addEventListener('submit', event => {event.preventDefault(); compare();});
form.addEventListener('input', () => {
  latest++;
  byId('results').hidden = true;
  byId('progress').textContent = '바뀐 조건으로 계산하려면 네 알고리즘 비교를 누르세요.';
  submitButton.disabled = !byId('journey').options.length;
});
try {
  const {journeys, fullMapAvailable = true} = await getData();
  byId('full-map-link').hidden = !fullMapAvailable;
  byId('landmark-mode').hidden = fullMapAvailable;
  for (const j of journeys) byId('journey').add(new Option(`${j.origin} → ${j.destination}`, j.id));
  for (let number = 1; number <= 10; number++) byId('seed').add(new Option(`시드 ${number}`, number));
  const example = journeys.find(j => j.id === 'southwest/southwest-jeonju-mokpo');
  if (example) byId('journey').value = example.id;
  byId('seed').value = '4';
  const params = new URLSearchParams(location.search);
  for (const key of fields) {
    if (!params.has(key)) continue;
    const field = byId(key), value = params.get(key);
    if (field.tagName === 'SELECT' && !Array.from(field.options).some(option => option.value === value)) continue;
    field.value = value;
  }
  if (!journeys.length) throw new Error('등록된 랜드마크 여정이 없습니다.');
  submitButton.disabled = false;
  if (form.checkValidity()) await compare();
} catch (error) {
  byId('progress').textContent = error.message;
}
