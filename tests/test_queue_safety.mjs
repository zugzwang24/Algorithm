import assert from 'node:assert/strict';
import test from 'node:test';
import { finishPair } from '../sites/ev-routing/web/queue-complete.js';
import { guardedChoice, guardDefaults, queueBackupLookup } from '../sites/ev-routing/web/queue-safety.js';

const trip={ origin:{lat:36,lon:127},destination:{lat:36.04,lon:127.02},vehicleProfile:'ray-ev',batteryKwh:35.2,socPercent:13 };
function plan(name, total, soc, approach=30) {
  return { available:true, totalSeconds:total,driveSeconds:total-30,chargeSeconds:30,waitSeconds:0,
    geometry:[[36,127],[36.01,127.01],[36.04,127.02]],totalCostWon:1000,arrivalSocPercent:5,
    stop:{ stationId:name,name,entrySide:'u',approachSeconds:approach,approachPointCount:2,
      arrivalSocPercent:soc,arrivalSocLowerBoundPercent:soc,departureSocPercent:40,energyKwh:5 } };
}
const confirmed = id=>({status:'reachable',backupStationId:id,backupName:id,roadDistanceM:500,requiredSocPercent:5.6});
const miss = {status:'unconfirmed'};
const lookup = async(t,s) => s.stationId === 'A' ? miss : confirmed('Other');
const choose = (opts,prior=null) => guardedChoice(opts,prior,trip,lookup,guardDefaults);

test('at departure a verified second site outranks a fast plan without one; feasible direct avoids all queues',async()=>{
  const routes=[plan('A',90,7),plan('B',200,9)];
  const picked=await choose(routes);
  assert.equal(picked.plan.stop.stationId,'B');
  assert.equal(picked.info.tier,'backup');
  const direct={...routes[0],stop:null,totalSeconds:150,arrivalSocPercent:5};
  assert.equal((await choose([...routes,direct])).info.tier,'direct');
  assert.equal(await choose([{...direct,arrivalSocPercent:4.9}]),null);
});

test('unavoidable low SOC chooses largest arrival slack; in motion keep unverified incumbent rather than gambling on a shorter queue',async()=>{
  const onlyA=plan('A',450,4.3), other=plan('B',80,3.1);
  assert.equal((await choose([other,onlyA])).plan,onlyA);
  assert.equal((await choose([other],onlyA)).plan,onlyA);
  const prior=plan('A',600,7), alternative=plan('C',70,6.1);
  const noEvidence = await guardedChoice([alternative],prior,trip,async()=>miss,guardDefaults);
  assert.equal(noEvidence.info.reason,'hold_no_backup');
  assert.equal(noEvidence.plan,prior);
  const newWitness=await choose([alternative],prior);
  assert.equal(newWitness.info.reason,'safety_upgrade');
});

test('a verified alternative with less than three minutes benefit cannot cause a diversion',async()=>{
  const old=plan('B',400,10), next=plan('C',230,9);
  assert.equal((await choose([next],old)).info.reason,'hold_margin');
  assert.equal((await choose([{...next,totalSeconds:210}],old)).info.reason,'switch_gain');
});

test('rounded SOC, an inadequate required margin, or self backup cannot certify reaching another site',async()=>{
  const partial=plan('A',110,5);
  delete partial.stop.arrivalSocLowerBoundPercent;
  assert.equal((await choose([partial])).info.tier,'low');
  const nominal=plan('B',60,6);
  for(const ref of [confirmed('B'),{...confirmed('C'), requiredSocPercent:6.01},null]) {
    const picked=await guardedChoice([nominal],null,trip,async()=>ref,guardDefaults);
    assert.equal(picked.info.tier,'reserve');
  }
});

test('backup requests cache only matching station, entry side, vehicle and usable energy',async()=>{
  const urls=[];
  const get=queueBackupLookup(async url=>{urls.push(new URL(url,'http://test').searchParams);return confirmed('B');});
  const stop=plan('A',120,7).stop;
  await get(trip,stop,7,5);await get(trip,stop,7,5);await get(trip,{...stop,entrySide:'v'},7,5);await get(trip,stop,6.99,5);
  assert.equal(urls.length,3);assert.equal(urls[0].get('entrySide'),'u');assert.equal(urls[2].get('socPercent'),'6.99');
});

function services({target=plan('A',180,10,120),alt=plan('B',190,7,120),wait=900, status='reachable', altArrivalWait=60}={}) {
  let escapes=0;const seen=[];
  return { get escapes(){return escapes;},seen, routes:async()=>[target],
    request:async url=>{
      const u=new URL(url,'http://test');
      if(u.pathname==='/api/queue/backup')return confirmed('B');
      if(u.pathname==='/api/queue/escape'){
        escapes++;assert.equal(u.searchParams.get('entrySide'),'u');assert.equal(u.searchParams.get('socPercent'),'10');
        assert.equal(u.searchParams.get('destLat'),String(trip.destination.lat));
        return {status,option:alt};
      }
      const epoch=+u.searchParams.get('queueEpoch');seen.push(epoch);
      return {queueEpoch:epoch,queueModel:'independent',waits:{A:epoch===0?0:wait,B:epoch<2?0:altArrivalWait}};
    } };
}
async function run(s, safety=true) { return finishPair(trip,3,'independent',{safety,request:s.request,roads:s.routes}); }

test('late-arrival queue spike uses validated escape before queuing; actual backup wait is observed on arrival',async()=>{
  const s=services();const both=await run(s);
  assert.equal(both.hold.totalSeconds,1080);assert.equal(both.replan.totalSeconds,1080);
  assert.equal(both.guarded.safety.final.stationName,'A');assert.equal(both.guarded.station,'B');
  assert.equal(both.guarded.arrivalDecision.reason,'verified_gain');assert.equal(s.escapes,1);
  assert.equal(both.guarded.diversions,1);assert.equal(both.guarded.checks,0);
  assert.equal(both.guarded.totalSeconds,120+190+60);
  assert.equal(both.guarded.waitSeconds,60);assert.equal(both.guardedDelta.savedSecondsVsHold,710);
  assert.equal(both.guarded.events[0].estimatedSavingSeconds,770);
  // The queue at time 240 was not used to make the decision at 120.
  assert.deepEqual(s.seen,[0,1,2]);
});

test('a promising backup can be worse by arrival; at most one escape even if its new wait spikes',async()=>{
  const s=services({altArrivalWait:1500});const result=await run(s);
  assert.equal(result.guarded.station,'B');assert.equal(s.escapes,1);
  assert.ok(result.guardedDelta.savedSecondsVsHold<0);
});

test('unconfirmed onward route, insufficient arrival energy, absent queue, or small gain keeps original plan',async()=>{
  for(const [params,reason] of [
    [{status:'unconfirmed'},'escape_unconfirmed'],[{alt:plan('B',190,4.8,120)},'escape_unconfirmed'],
    [{wait:200},'insufficient_gain'],[{wait:0},'no_queue'],
    [{target:plan('A',180,4.9,120)},'no_backup']]) {
    const s=services(params);const result=await run(s);
    assert.equal(result.guarded.station,'A');assert.equal(result.guarded.diversions,0);
    assert.equal(result.guarded.arrivalDecision.reason,reason);
    assert.equal(result.guarded.safety.belowReserveChecks,reason==='no_backup'?1:0);
  }
});

test('guard disabled leaves existing outputs and request behavior untouched',async()=>{
  const s=services();const output=await run(s,false);
  assert.ok(!Object.hasOwn(output,'guarded'));assert.equal(s.escapes,0);assert.deepEqual(s.seen,[0,1]);
});

test('moving with low charge, a sudden queue surge cannot trade the last feasible stop for a riskier detour',async()=>{
  const original=plan('A',260,4.3,180), detour=plan('B',120,1.8,60);
  const roads=async t=>t.heading?[detour]:[original];
  const request=async url=>{
    const epoch=+new URL(url,'http://test').searchParams.get('queueEpoch');
    assert.match(url,/api\/waits/);
    return {queueEpoch:epoch,queueModel:'independent',waits:{A:epoch?900:0,B:0}};
  };
  const result=await finishPair(trip,3,'independent',{roads,request,safety:true});
  assert.equal(result.replan.station,'B');assert.equal(result.replan.diversions,1);
  assert.equal(result.guarded.station,'A');assert.equal(result.guarded.diversions,0);
  assert.equal(result.guarded.safety.final.tier,'low');
  assert.equal(result.guarded.arrivalDecision.reason,'no_backup');
  assert.ok(result.guardedDelta.savedSecondsVsReplan<0);
});
