// Run alongside serve.py. Uses exactly the same completed-trip simulator as the page.
import { writeFile, rename } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { finishPair, queueRoads } from './web/queue-complete.js';

const arg = process.argv.slice(2);
const base = arg[0] ?? 'http://127.0.0.1:8765';
const destination = arg[1] ?? fileURLToPath(new URL('./experiments/queue-policy-finish.json', import.meta.url));
const landmarks = [
  ['seoul-gocheok', ['서울역','Seoul Station',37.554722,126.970833], ['고척스카이돔','Gocheok Sky Dome',37.4985266,126.8662741],9],
  ['busan-haeundae', ['부산역','Busan Station',35.115240,129.041420], ['해운대역','Haeundae Station',35.1637531,129.1587469],10],
  ['daejeon-airport', ['대전역','Daejeon Station',36.332514,127.434086], ['청주국제공항','Cheongju International Airport',36.7245289,127.4960386],13],
];

async function request(url, options) {
  const response = await fetch(base + url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error ?? response.statusText);
  return data;
}
const output = { cadenceSeconds: 120, objective: 'minimum total time', roadMethod: 'directed OSM with vehicle heading; one charging stop',
  vehicleModel: 'Ray EV, 35.2 kWh, 5.1 km/kWh, charging power capped at 37 kW and a 5% destination reserve',
  comparison: 'Shared seed and departure plan. A time-first driver can reconsider every two simulated minutes before joining a queue. At station arrival the experienced queue is locked; neither driver affects the station clock.',
  geometry: 'OSM directed road geometry. Between updates, interpolate distance and energy uniformly over the time of the active approach.',
  units: 'Seconds from departure; charging bills in estimated KRW for KEPCO members. Saved time and cost equal held plan minus replanned trip.',
  queueModels: { independent: 'Independent draw per station and tick', persistent: 'Two minutes of service per tick; 25% new service demand of 3–12 minutes; continuous service between ticks' },
  stationExample: { id: '3084', name: '국립 중앙 박물관', englishName: 'National Museum of Korea', seed: 4 }, journeys: [] };
for (const model of Object.keys(output.queueModels)) {
  output.stationExample[model] = [];
  for (let epoch = 0; epoch <= 6; epoch++) {
    const snapshot = await request(`/api/waits?seed=4&queueEpoch=${epoch}&queueModel=${model}`);
    output.stationExample[model].push(snapshot.waits[output.stationExample.id] / 60);
  }
}
for (const [id, start, end, socPercent] of landmarks) {
  if (arg[2] && id !== arg[2]) continue;
  const place = ([label,englishLabel,lat,lon]) => ({ label,englishLabel,lat,lon });
  const trip = { origin:place(start), destination:place(end), socPercent, batteryKwh:35.2, vehicleProfile:'ray-ev' };
  const journey = { id, trip, runs: [] };
  output.journeys.push(journey);
  const roads = queueRoads(request);
  for (let seed = 1; seed <= 10; seed++) {
    for (const model of Object.keys(output.queueModels)) {
      const row = await finishPair(trip, seed, model, { request, roads });
      journey.runs.push(row);
      console.log(id, seed, model, row.savedSeconds, row.replan?.diversions);
    }
  }
}
if (!output.journeys.length) throw new Error('Unknown journey.');
await writeFile(destination+'.tmp', JSON.stringify(output, null, 2)+'\n');
await rename(destination+'.tmp',destination);
