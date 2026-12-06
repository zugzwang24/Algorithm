import { keepPlan, pointOnPath, preparePath } from './queue-route.js';
import { arrivalFloor, guardedChoice, guardSettings, queueBackupLookup } from './queue-safety.js';

const interval = 120;

export function arrivalWait(snapshot, stationId, elapsed, model) {
  const queued = snapshot.waits[stationId];
  if (!Number.isFinite(queued)) throw new Error('충전소 대기 관측값이 없습니다.');
  return model === 'persistent' ? Math.max(0, queued - (elapsed - snapshot.queueEpoch * interval)) : queued;
}

function withWait(plan, wait) {
  return { ...plan, totalSeconds: plan.totalSeconds + wait - plan.waitSeconds, waitSeconds: wait,
    stop: plan.stop ? { ...plan.stop, waitSeconds: wait } : null };
}

function fastest(options, snapshot, eligible) {
  let best = null;
  for (const option of options) {
    const plan = withWait(option, option.stop ? snapshot.waits[option.stop.stationId] : 0);
    if (eligible && !eligible(plan)) continue;
    if (!best || plan.totalSeconds < best.totalSeconds) best = plan;
  }
  return best;
}

// Cache only road choices (independent of the queue) and share the station
// clock across both policies. Only snapshots at or before the car's clock
// are exposed to the planner.
export function queueRoads(request, signal) {
  const roads = new Map();
  return async (trip) => {
    const key = JSON.stringify([trip.origin.lat, trip.origin.lon, trip.destination.lat, trip.destination.lon,
      trip.vehicleProfile, trip.batteryKwh, trip.socPercent, trip.heading?.lat, trip.heading?.lon]);
    if (!roads.has(key)) {
      const result = await request('/api/queue/options', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(trip), signal });
      roads.set(key, result.options);
    }
    return roads.get(key);
  };
}

export async function finishPair(trip, seed, model, { request, roads, signal, update = () => {}, safety = false, backup, switchControl }) {
  const {minSavingSeconds = 0, maxStationChanges = Infinity} = switchControl ?? {};
  if (!Number.isFinite(minSavingSeconds) || minSavingSeconds < 0 ||
      (maxStationChanges !== Infinity && (!Number.isSafeInteger(maxStationChanges) || maxStationChanges < 0))) {
    throw new RangeError('Expected a nonnegative ETA saving in seconds and a nonnegative integer switch limit.');
  }
  const snapshots = new Map();
  async function observe(elapsed) {
    const epoch = Math.floor(elapsed / interval);
    if (!snapshots.has(epoch)) {
      const snapshot = await request(`/api/waits?seed=${seed}&queueEpoch=${epoch}&queueModel=${model}`, { signal });
      if (snapshot.queueEpoch !== epoch || snapshot.queueModel !== model) throw new Error('대기 관측 시점이 일치하지 않습니다.');
      snapshots.set(epoch, snapshot);
    }
    return snapshots.get(epoch);
  }
  const initialOptions = await roads(trip);
  const initialSnapshot = await observe(0);
  const initial = fastest(initialOptions, initialSnapshot);
  if (!initial) return { seed, model, available: false };
  const settings = safety && guardSettings(safety);
  const lookup = safety && (backup ?? queueBackupLookup(request, signal));
  const reprice = (options, snapshot) => options.map(option =>
    withWait(option, option.stop ? snapshot.waits[option.stop.stationId] : 0));

  async function complete(adaptive, guarded = false) {
    let plan = initial;
    let elapsed = 0;
    let energy = trip.socPercent;
    const events = [];
    let checks = 0;
    let stationChanges = 0;
    let log, arrivalDecision = null;
    function record(info) {
      log.final = info;
      if (info.tier === 'reserve' || info.tier === 'low') log.unconfirmedChecks += 1;
      if (info.tier === 'low') log.belowReserveChecks += 1;
    }
    if (guarded) {
      const choice = await guardedChoice(reprice(initialOptions, initialSnapshot), null, trip, lookup, settings);
      if (!choice) return { available:false };
      log = { ...settings, initial:choice.info, unconfirmedChecks:0, belowReserveChecks:0 };
      record(choice.info);
      plan = choice.plan;
    }
    while (adaptive && plan.stop) {
      const tick = (Math.floor(elapsed / interval) + 1) * interval;
      const seconds = tick - elapsed;
      const approach = plan.stop.approachSeconds;
      if (seconds >= approach) break;
      const progress = seconds / approach;
      const path = preparePath(plan.geometry.slice(0, plan.stop.approachPointCount));
      const point = pointOnPath(path, progress);
      if (!point.heading) break;
      point.elapsed = seconds;
      energy += ((guarded ? arrivalFloor(plan.stop) ?? 0 : plan.stop.arrivalSocPercent) - energy) * progress;
      const snapshot = await observe(tick);
      const prior = keepPlan(plan, point, snapshot.waits[plan.stop.stationId]);
      const liveTrip = { ...trip, origin: point.origin, heading: point.heading, socPercent:energy };
      const options = await roads(liveTrip);
      let revised, change;
      if (guarded) {
        const choice = await guardedChoice(reprice(options,snapshot), prior, liveTrip, lookup, settings);
        record(choice.info);
        revised = choice.plan;
        change = revised !== prior;
      } else {
        // Apply the optional threshold and cap to changes of station, including
        // abandoning the stop for a direct route. A better road to the same
        // station remains eligible after the switch allowance has been spent.
        revised = fastest(options, snapshot, switchControl && (p =>
          (p.stop?.stationId ?? null) === prior.stop.stationId ||
          (stationChanges < maxStationChanges && prior.totalSeconds - p.totalSeconds >= minSavingSeconds - 1e-9)));
        change = revised && revised.totalSeconds < prior.totalSeconds - 0.01;
      }
      checks += 1;
      if (change) {
        const event = { clockSeconds: tick, from: prior.stop.stationId, fromName: prior.stop.name,
          to: revised.stop?.stationId ?? null, toName: revised.stop?.name ?? null,
          estimatedSavingSeconds: +(prior.totalSeconds - revised.totalSeconds).toFixed(2) };
        events.push(event);
        if (event.from !== event.to) stationChanges++;
        plan = revised;
      } else {
        plan = prior;
      }
      elapsed = tick;
      update({ seed, model, elapsed, checks });
    }
    let stationArrival = plan.stop ? elapsed + plan.stop.approachSeconds : null;
    const arrivalSnapshot = plan.stop ? await observe(stationArrival) : null;
    let lockedWait = plan.stop ? arrivalWait(arrivalSnapshot, plan.stop.stationId, stationArrival, model) : 0;
    if (guarded && plan.stop) {
      const primary = plan.stop;
      const witness = log.final;
      arrivalDecision = { action:'stayed', reason:'no_backup', fromName:primary.name, toName:null,
        initialWaitSeconds:lockedWait, estimatedSavingSeconds:null };
      if (!lockedWait) arrivalDecision.reason = 'no_queue';
      else if (witness.tier === 'backup') {
        const query = new URLSearchParams({
          stationId:primary.stationId, backupStationId:witness.backupStationId,
          socPercent:String(witness.arrivalSocLowerBoundPercent), reservePercent:String(settings.reservePercent),
          vehicleProfile:trip.vehicleProfile ?? 'custom', batteryKwh:String(trip.batteryKwh),
          destLat:String(trip.destination.lat), destLon:String(trip.destination.lon),
        });
        if (primary.entrySide != null) query.set('entrySide',String(primary.entrySide));
        let response;
        try { response = await request('/api/queue/escape?' + query, { signal }); }
        catch (e) { if (signal?.aborted || e?.name === 'AbortError') throw e; }
        const escape = response?.option;
        arrivalDecision.reason = 'escape_unconfirmed';
        if (response?.status === 'reachable' && escape?.available && escape.stop &&
            String(escape.stop.stationId) === String(witness.backupStationId) &&
            (arrivalFloor(escape.stop) ?? -1) >= settings.reservePercent && escape.arrivalSocPercent >= 5) {
          const alternateWait = arrivalWait(arrivalSnapshot, escape.stop.stationId, stationArrival, model);
          const alt = withWait(escape,alternateWait);
          const remain = plan.driveSeconds - primary.approachSeconds + plan.chargeSeconds + lockedWait;
          const gain = remain - alt.totalSeconds;
          arrivalDecision.estimatedSavingSeconds = +gain.toFixed(2);
          arrivalDecision.toName = escape.stop.name;
          arrivalDecision.reason = 'insufficient_gain';
          if (gain > 0.01 && gain >= settings.switchMarginSeconds) {
            arrivalDecision.action = 'switched';
            arrivalDecision.reason = 'verified_gain';
            events.push({ clockSeconds:stationArrival, from:primary.stationId, fromName:primary.name, to:alt.stop.stationId,
              toName:alt.stop.name, estimatedSavingSeconds:+gain.toFixed(2), phase:'before-joining-queue' });
            elapsed = stationArrival;
            plan = alt;
            stationArrival = elapsed + alt.stop.approachSeconds;
            lockedWait = arrivalWait(await observe(stationArrival), alt.stop.stationId, stationArrival, model);
          }
        }
      }
    }
    const total = elapsed + plan.driveSeconds + plan.chargeSeconds + lockedWait;
    return {
      totalSeconds: +total.toFixed(2), driveSeconds: +(elapsed + plan.driveSeconds).toFixed(2),
      waitSeconds: +lockedWait.toFixed(2), chargeSeconds: plan.chargeSeconds, costWon: plan.totalCostWon,
      station: plan.stop?.name ?? null, stationId: plan.stop?.stationId ?? null, energyKwh: plan.stop?.energyKwh ?? 0,
      arrivalSocPercent: plan.arrivalSocPercent, stationArrivalSeconds: stationArrival === null ? null : +stationArrival.toFixed(2),
      checks, diversions: events.filter(event => event.from !== event.to).length, events,
      ...(safety && { stationArrivalSocPercent:plan.stop?.arrivalSocPercent ?? null,
        stationArrivalSocLowerBoundPercent:plan.stop ? arrivalFloor(plan.stop) : null,
        stationEntrySide:plan.stop?.entrySide ?? null }),
      ...(guarded && { available:true, initialStation:log.initial.stationName, safety:log, arrivalDecision }),
    };
  }
  const hold = await complete(false);
  const replan = await complete(true);
  const output = { seed, model, available: true, initialStation: initial.stop?.name ?? null, hold, replan,
    savedSeconds: +(hold.totalSeconds - replan.totalSeconds).toFixed(2), savedWon: +(hold.costWon - replan.costWon).toFixed(2) };
  if (safety) {
    const guarded = await complete(true, true);
    output.guarded = guarded;
    if (guarded.available) output.guardedDelta = {
      savedSecondsVsHold:+(hold.totalSeconds - guarded.totalSeconds).toFixed(2),
      savedSecondsVsReplan:+(replan.totalSeconds - guarded.totalSeconds).toFixed(2),
      savedWonVsHold:+(hold.costWon - guarded.costWon).toFixed(2),
      savedWonVsReplan:+(replan.costWon - guarded.costWon).toFixed(2),
    };
  }
  return output;
}
