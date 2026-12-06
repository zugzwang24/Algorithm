// A backup is an energy-feasible directed trip from the target station's entrance
// to a different charging site before buying any energy. It is not a queue forecast.
export const guardDefaults = Object.freeze({ reservePercent: 5, switchMarginSeconds: 180 });

export function guardSettings(value = true) {
  const settings = { ...guardDefaults, ...(value === true ? {} : value) };
  if (!Number.isFinite(settings.reservePercent) || settings.reservePercent < 0 || settings.reservePercent > 100 ||
      !Number.isFinite(settings.switchMarginSeconds) || settings.switchMarginSeconds < 0) {
    throw new Error('잘못된 충전소 안전 여유 또는 변경 기준입니다.');
  }
  return settings;
}

export function arrivalFloor(stop) {
  if (Number.isFinite(stop.arrivalSocLowerBoundPercent)) return stop.arrivalSocLowerBoundPercent;
  // The legacy API rounds percent to two decimals. Its displayed 5.00% cannot certify 5%.
  return Number.isFinite(stop.arrivalSocPercent) ? Math.max(0, stop.arrivalSocPercent - 0.005001) : null;
}

export function queueBackupLookup(request, signal) {
  const cache = new Map();
  return async (trip, stop, soc, reserve) => {
    const params = new URLSearchParams({
      stationId: stop.stationId, vehicleProfile:trip.vehicleProfile ?? 'custom',
      batteryKwh:String(trip.batteryKwh), socPercent:String(soc), reservePercent:String(reserve),
    });
    if (stop.entrySide != null) params.set('entrySide',String(stop.entrySide));
    const url = '/api/queue/backup?' + params;
    if (!cache.has(url)) cache.set(url, request(url, { signal }));
    try { return await cache.get(url); }
    catch (error) {
      cache.delete(url);
      if (signal?.aborted || error?.name === 'AbortError') throw error;
      return { status:'unconfirmed', reason:'lookup_failed' };
    }
  };
}

const rank = { low:0, reserve:1, backup:2, direct:3 };
async function assess(plan, trip, backup, settings) {
  if (!plan || plan.available === false || !Number.isFinite(plan.totalSeconds)) return null;
  const stop = plan.stop;
  const info = {
    stationId:stop?.stationId ?? null, stationName:stop?.name ?? null,
    stationArrivalSocPercent:stop?.arrivalSocPercent ?? null,
    arrivalSocLowerBoundPercent:stop ? arrivalFloor(stop) : null,
    backupStationId:null, backupName:null, roadDistanceM:null, requiredSocPercent:null,
  };
  if (!stop) {
    // The backend admits a direct plan only if the destination reserve can be met.
    if (!Number.isFinite(plan.arrivalSocPercent) || plan.arrivalSocPercent < settings.reservePercent) return null;
    return { plan, info:{ ...info, tier:'direct' } };
  }
  if (info.arrivalSocLowerBoundPercent === null || info.arrivalSocLowerBoundPercent < settings.reservePercent) {
    return { plan, info:{ ...info, tier:'low' } };
  }
  const witness = await backup(trip, stop, info.arrivalSocLowerBoundPercent, settings.reservePercent);
  if (witness?.status === 'reachable' && witness.backupStationId != null &&
      String(witness.backupStationId) !== String(stop.stationId) &&
      Number.isFinite(witness.requiredSocPercent) && witness.requiredSocPercent <= info.arrivalSocLowerBoundPercent) {
    return { plan, info:{ ...info, tier:'backup', backupStationId:witness.backupStationId,
      backupName:witness.backupName, roadDistanceM:witness.roadDistanceM, requiredSocPercent:witness.requiredSocPercent } };
  }
  return { plan, info:{ ...info, tier:'reserve', lookupReason:witness?.reason ?? 'unconfirmed' } };
}

function compare(a,b) {
  const tier = rank[b.info.tier] - rank[a.info.tier];
  if (tier) return tier;
  if (a.info.tier === 'low') {
    const reserve = (b.info.arrivalSocLowerBoundPercent ?? -1) - (a.info.arrivalSocLowerBoundPercent ?? -1);
    if (reserve) return reserve;
  }
  return a.plan.totalSeconds - b.plan.totalSeconds;
}

// Before departure a verified second site outranks a shorter time, even if the
// fastest first stop is technically reachable. Once committed, avoid trading
// a sole reachable station for another unverified detour to save a few minutes.
export async function guardedChoice(options, incumbent, trip, backup, settings) {
  const evaluated = [];
  const prior = incumbent && await assess(incumbent, trip, backup, settings);
  if (prior) evaluated.push(prior);
  for (const option of options) {
    const candidate = await assess(option, trip, backup, settings);
    if (candidate) evaluated.push(candidate);
  }
  const best = evaluated.sort(compare)[0];
  if (!best) return null;
  const select = (candidate,reason) => ({ plan:candidate.plan, info:{ ...candidate.info, reason } });
  if (!prior) return select(best, 'initial_' + best.info.tier);
  if (rank[best.info.tier] > rank[prior.info.tier]) return select(best, 'safety_upgrade');
  if (best === prior) return select(prior, 'hold_no_better');
  const gain = prior.plan.totalSeconds - best.plan.totalSeconds;
  if (best.info.stationId === prior.info.stationId) {
    if (gain > 0.01 && !(best.info.tier === 'low' &&
        best.info.arrivalSocLowerBoundPercent < prior.info.arrivalSocLowerBoundPercent)) {
      return select(best, 'same_station_improvement');
    }
    return select(prior, 'hold_no_better');
  }
  if (rank[best.info.tier] < rank.backup) return select(prior, 'hold_no_backup');
  if (gain > 0.01 && gain >= settings.switchMarginSeconds) return select(best, 'switch_gain');
  return select(prior, 'hold_margin');
}
