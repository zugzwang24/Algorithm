// Condition on continuing to a named first stop; vary the queue without changing the OSM roads.
import { writeFile } from 'node:fs/promises';
import { finishPair } from './web/queue-complete.js';
const base=process.argv[2]??'http://127.0.0.1:8765';
const results=[];
async function real(url,opts={}) {
  const res=await fetch(base+url,opts); if(!res.ok) throw Error(await res.text());
  return res.json();
}
const {stations}=await real('/api/bootstrap');
const start={label:'서울역',lat:37.554722,lon:126.970833}, dest={label:'고척스카이돔',lat:37.4985266,lon:126.8662741};
const primary='283';
// These departure levels put this approach on opposite sides of the backup's
// 6.4032% minimum SOC at the first site, given the 5% reserve at the second.
for(const socPercent of [8,9]) {
  const trip={origin:start,destination:dest,socPercent,batteryKwh:35.2,vehicleProfile:'ray-ev'};
  const raw=await real('/api/queue/options',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(trip)});
  const options=raw.options.filter(p=>p.stop?.stationId===primary).sort((a,b)=>a.totalSeconds-b.totalSeconds);
  if(!options.length) throw Error('Could not reconstruct the prespecified first stop');
  const plan=options[0], epochAtArrival=Math.floor(plan.stop.approachSeconds/120);
  if(epochAtArrival<1) throw Error('Arrival must follow the departure epoch');
  for (const [caseName,queueMinutes,otherMinutes] of [['no-queue',0,0],['primary-queue',25,0],['both-queues',25,25]]) {
    const request=(url,options)=>{
      if (!url.startsWith('/api/waits?')) return real(url,options);
      const epoch=Number(new URL(base+url).searchParams.get('queueEpoch'));
      // These are deliberately constructed station-queue fields, not measured waits.
      const waits=Object.fromEntries(stations.map(s=>[s.id,epoch<epochAtArrival ? 0 : 60*(s.id===primary ? queueMinutes : otherMinutes)]));
      return {queueEpoch:epoch,queueModel:'independent',waits};
    };
    const run=await finishPair(trip,1,'independent',{request,roads:async t=>t.heading?[]:[plan],safety:true});
    if(!run.guarded?.available) throw Error('The committed car could not be simulated');
    results.push({caseName,startSocPercent:socPercent,primaryArrivalSocPercent:plan.stop.arrivalSocLowerBoundPercent,
      waitAtPrimaryMinutes:queueMinutes,waitAtOtherSitesMinutes:otherMinutes,firstStop:plan.stop.name,
      initialPlanAgreed:run.hold.stationId===primary&&run.guarded.initialStation===plan.stop.name,
      heldSeconds:run.hold.totalSeconds,guardedSeconds:run.guarded.totalSeconds,savedSeconds:run.guardedDelta.savedSecondsVsHold,
      decision:run.guarded.arrivalDecision,witness:run.guarded.safety.final,actualChargedAt:run.guarded.station});
  }
}
const output={scope:'Controlled stress test on real directed road options from Seoul Station to Gocheok Sky Dome. All policies are committed to the MMCA Seoul first stop until arrival. Only before queue entry can the new policy divert. Queues are deliberately set at the arrival epoch (2 min bins), including clear and simultaneous-queue controls. One visit to an alternative is allowed.',results};
await writeFile(new URL('./experiments/queue-arrival-shock.json',import.meta.url),JSON.stringify(output,null,2)+'\n');
console.table(results.map(x=>({case:x.caseName,soc:x.primaryArrivalSocPercent,action:x.decision.action,actual:x.actualChargedAt,saved:x.savedSeconds})));
