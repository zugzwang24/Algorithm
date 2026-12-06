// Re-run the two cited slide 6 trips after changing only the station-switch rule.
// node run_switch_control_cases.mjs [baseUrl] [all|seoul-gocheok|daejeon-airport] [output.json]
import { deepStrictEqual, ok } from 'node:assert';
import { readFile, rename, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { finishPair, queueRoads } from './web/queue-complete.js';

const [base='http://127.0.0.1:8765', filter='all', path] = process.argv.slice(2);
const original = JSON.parse(await readFile(new URL('./experiments/queue-policy-finish.json',import.meta.url),'utf8'));
const cases = [['seoul-gocheok','persistent'],['daejeon-airport','independent']]
  .filter(([id])=>filter==='all' || id===filter);
ok(cases.length,'Unknown trip filter');
const output=path??fileURLToPath(new URL('./experiments/queue-switch-controls'+(filter==='all'?'':'-'+filter)+'.json',import.meta.url));
const policies = [
  ['baseline',undefined],
  ['threeMinutes',{minSavingSeconds:180}],
  ['oneSwitch',{maxStationChanges:1}],
  ['threeMinutesOneSwitch',{minSavingSeconds:180,maxStationChanges:1}],
  ['fiveMinutes',{minSavingSeconds:300}],
];
const snapshots=new Map();
async function request(url,opts={}) {
  const cacheable=url.startsWith('/api/waits?');
  if(cacheable && snapshots.has(url)) return snapshots.get(url);
  const res=await fetch(base+url,opts);
  if(!res.ok) throw Error(res.status+' '+url+' '+await res.text());
  const data=await res.json();
  if(cacheable) snapshots.set(url,data);
  return data;
}
const run={scope:'Two named seed-2 trips from slide 6; simulated elapsed time, one charging visit, actual arrival wait applied, 120s queue updates; no reserve-aware policy. Positive savedSeconds means earlier than holding. The same-station route can still improve after the change budget is exhausted.',
  archive:'queue-policy-finish.json',cases:[]};
for(const [id,model] of cases) {
  const trip=original.journeys.find(j=>j.id===id);
  const archived=trip.runs.find(r=>r.model===model && r.seed===2);
  const roads=queueRoads(request); // Exact coordinate, heading and SOC key; holds no future waits.
  const row={id,model,seed:2,trip:trip.trip,policies:{}};
  for(const [name,switchControl] of policies) {
    const r=await finishPair(trip.trip,2,model,{request,roads,switchControl});
    ok(r.available);
    deepStrictEqual(r.hold,archived.hold,'Hold outcome should reproduce archive');
    if(name==='baseline') {
      deepStrictEqual(r.replan,archived.replan,'Default replan outcome should reproduce archive');
      deepStrictEqual(r.savedSeconds,archived.savedSeconds);
      row.hold=r.hold;
    }
    if(switchControl?.maxStationChanges!==undefined) ok(r.replan.diversions<=switchControl.maxStationChanges);
    row.policies[name]={switchControl:switchControl??{},savedSeconds:r.savedSeconds,replan:r.replan};
    console.log(id,name,'total seconds',r.replan.totalSeconds,'switches',r.replan.diversions,'saved vs hold',r.savedSeconds);
  }
  run.cases.push(row);
}
await writeFile(output+'.tmp',JSON.stringify(run,null,2)+'\n');
await rename(output+'.tmp',output);
