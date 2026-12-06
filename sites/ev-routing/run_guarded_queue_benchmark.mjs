// Re-evaluate the original three journeys and 60 station clocks without changing the baseline archive.
import { readFile, writeFile, rename } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { finishPair, queueRoads } from './web/queue-complete.js';
import { queueBackupLookup } from './web/queue-safety.js';

const merge = process.argv[2]==='--merge';
const base = process.argv[2] ?? 'http://127.0.0.1:8765';
const original = JSON.parse(await readFile(new URL('./experiments/queue-policy-finish.json',import.meta.url),'utf8'));
const output = process.argv[3] ?? fileURLToPath(new URL('./experiments/queue-policy-guarded.json',import.meta.url));
const cache = new Map();
async function request(url, opts = {}) {
  if (!opts.method && cache.has(url)) return cache.get(url);
  const res = await fetch(base + url,opts);
  if (!res.ok) throw Error(res.status + ' ' + url + ' ' + await res.text());
  const data = await res.json();
  if (!opts.method) cache.set(url,data);
  return data;
}
const lookup = queueBackupLookup(request);
const result = {
  model:'3 trips × 10 seeds × 2 simulated queues. Time-first policies share a 120s clock. Guard can choose a different station initially, with a 5% reserve at the backup and a 180s switch threshold within the same protected tier.',
  baseline:'queue-policy-finish.json', journeys:[],
};
for (const {id,trip,runs} of original.journeys) {
  if (merge) {
    const partFile=process.argv.slice(4).find(f=>f.endsWith(id+'.json'));
    if (!partFile) throw Error('Missing benchmark part for '+id);
    const part=JSON.parse(await readFile(partFile,'utf8')).journeys.find(j=>j.id===id);
    const pairs=x=>x.runs.map(r=>[r.seed,r.model,r.hold.totalSeconds,r.replan.totalSeconds]);
    if (JSON.stringify(pairs(part))!==JSON.stringify(pairs({runs}))) throw Error('Invalid part for '+id);
    result.journeys.push(part); continue;
  }
  if (process.argv[4] && process.argv[4]!==id) continue;
  const j = {id,trip,runs:[]};
  result.journeys.push(j);
  const roads = queueRoads(request);
  for (const saved of runs) {
    const r = await finishPair(trip,saved.seed,saved.model,{request,roads,safety:true,backup:lookup});
    // Compare actual observations, not the prospective saving at rerouting time.
    for (const policy of ['hold','replan']) {
      const a = r[policy], b = saved[policy];
      if (Math.abs(a.totalSeconds-b.totalSeconds)>0.011 || a.stationId!==b.stationId || a.diversions!==b.diversions)
        throw Error('Archived baseline differs: '+ JSON.stringify([id,saved.seed,saved.model,policy,a.totalSeconds,b.totalSeconds]));
    }
    if (!r.guarded?.available) throw Error('Guarded route unavailable: '+id);
    for (const policy of ['hold','replan','guarded']) {
      const arm=r[policy], soc=arm.stationArrivalSocLowerBoundPercent;
      if (arm.stationId && Number.isFinite(soc)) {
        const b=await lookup(trip,{stationId:arm.stationId,entrySide:arm.stationEntrySide},soc,5);
        if(b.reason==='lookup_failed') throw Error('Audit failed at '+arm.stationId);
        arm.finalWitness={status:b.status,backupStationId:b.backupStationId,requiredSocPercent:b.requiredSocPercent,reason:b.reason};
      }
    }
    j.runs.push(r);
    console.log(id,r.seed,r.model,r.guardedDelta.savedSecondsVsReplan,r.guarded.safety.final.tier,r.guarded.arrivalDecision?.action);
  }
}
const all=result.journeys.flatMap(j=>j.runs);
if (!all.length) throw Error('No benchmark cases');
const mean=a=>a.reduce((x,y)=>x+y,0)/a.length;
const round=x=>Math.round(x*100)/100;
const wholeSeconds=all.map(r=>Math.sign(r.guardedDelta.savedSecondsVsReplan)*Math.round(Math.abs(r.guardedDelta.savedSecondsVsReplan)));
result.summary={
  n:all.length,
  guardVsReplan:{ faster:all.filter(r=>r.guardedDelta.savedSecondsVsReplan>0).length,
    same:all.filter(r=>r.guardedDelta.savedSecondsVsReplan===0).length,slower:all.filter(r=>r.guardedDelta.savedSecondsVsReplan<0).length,
    meanSavedSeconds:round(mean(all.map(r=>r.guardedDelta.savedSecondsVsReplan))),
    worstSavedSeconds:Math.min(...all.map(r=>r.guardedDelta.savedSecondsVsReplan)),
    bestSavedSeconds:Math.max(...all.map(r=>r.guardedDelta.savedSecondsVsReplan))},
  guardVsReplanWholeSeconds:{faster:wholeSeconds.filter(x=>x>0).length,same:wholeSeconds.filter(x=>x===0).length,slower:wholeSeconds.filter(x=>x<0).length},
  beforeQueueDepartures:all.filter(r=>r.guarded.arrivalDecision?.action==='switched').length,
  policies:Object.fromEntries(['hold','replan','guarded'].map(k=>[k,{
    diversions:all.reduce((n,r)=>n+r[k].diversions,0),
    audited:all.filter(r=>r[k].finalWitness).length,
    finalStationWithVerifiedBackup:all.filter(r=>r[k].finalWitness?.status==='reachable').length,
    finalStationBelowReserve:all.filter(r=>Number.isFinite(r[k].stationArrivalSocLowerBoundPercent)&&r[k].stationArrivalSocLowerBoundPercent<5).length,
  }]))};
await writeFile(output+'.tmp',JSON.stringify(result)+'\n'); await rename(output+'.tmp',output);
console.log(JSON.stringify(result.summary,null,2));
