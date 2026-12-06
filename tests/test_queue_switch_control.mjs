import assert from 'node:assert/strict';
import test from 'node:test';
import {finishPair} from '../sites/ev-routing/web/queue-complete.js';

const trip={origin:{lat:36,lon:127},destination:{lat:36,lon:127.04},socPercent:14};
const line=[[36,127],[36,127.01],[36,127.02],[36,127.04]];
function via(id,approach,onward) {
  return {available:true, geometry:line, driveSeconds:approach+onward, waitSeconds:0,
    chargeSeconds:0,totalSeconds:approach+onward,totalCostWon:0,arrivalSocPercent:5,
    stop:{stationId:id,name:id,approachSeconds:approach,approachPointCount:3,
      arrivalSocPercent:8,departureSocPercent:22,energyKwh:4.9}};
}
const direct={available:true,geometry:line,stop:null,driveSeconds:100,waitSeconds:0,chargeSeconds:0,
  totalSeconds:100,totalCostWon:0,arrivalSocPercent:6};
async function simulate(updates,switchControl) {
  let i=0;
  const request=async url=>{
    const q=new URL(url,'http://localhost').searchParams;
    return {queueEpoch:Number(q.get('queueEpoch')),queueModel:q.get('queueModel'),waits:{A:0,B:0,C:0}};
  };
  return finishPair(trip,2,'independent',{request,roads:async t=>t.heading?(updates[i++] ?? []):[via('A',300,500)],switchControl});
}

test('saving threshold includes the boundary and excludes a slightly smaller station gain',async()=>{
  // 680 s remain on the original route when the first update arrives.
  const yes=await simulate([[via('B',60,440)]],{minSavingSeconds:180});
  const no=await simulate([[via('B',60,440.01)]],{minSavingSeconds:180});
  assert.equal(yes.replan.diversions,1);
  assert.equal(yes.replan.events[0].estimatedSavingSeconds,180);
  assert.equal(no.replan.diversions,0);
  assert.equal(no.replan.totalSeconds,no.hold.totalSeconds);
});

test('once capped the planner can still take a better road to the same station',async()=>{
  const updates=[[via('B',200,300)],[via('C',30,100),via('B',60,300)]];
  const uncapped=await simulate(updates,{minSavingSeconds:180});
  const capped=await simulate(updates,{minSavingSeconds:180,maxStationChanges:1});
  assert.equal(uncapped.replan.stationId,'C');
  assert.equal(uncapped.replan.diversions,2);
  assert.equal(capped.replan.stationId,'B');
  assert.equal(capped.replan.diversions,1);
  assert.deepEqual(capped.replan.events.map(e=>[e.from,e.to,e.estimatedSavingSeconds]),
    [['A','B',180],['B','B',20]]);
});

test('station-preserving update does not consume quota; leaving for a direct plan does',async()=>{
  const updates=[[via('A',160,500)],[direct]];
  const one=await simulate(updates,{maxStationChanges:1});
  const zero=await simulate(updates,{maxStationChanges:0});
  assert.deepEqual(one.replan.events.map(e=>e.to),['A',null]);
  assert.equal(one.replan.diversions,1);
  assert.equal(zero.replan.diversions,0);
  assert.equal(zero.replan.totalSeconds,780);
});

test('neutral controls reproduce legacy policy and invalid thresholds or limits fail',async()=>{
  const updates=[[via('B',200,300)],[via('C',30,100)]];
  assert.deepEqual(await simulate(updates,{}),await simulate(updates,undefined));
  for (const invalid of [{minSavingSeconds:-1},{maxStationChanges:1.5},{maxStationChanges:-1}])
    await assert.rejects(simulate([],invalid),RangeError);
});
