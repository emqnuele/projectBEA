import { locale, t } from '../i18n/index.js';

// the engine compares scene names the same way
const same = (name) => String(name).trim().toLowerCase();

/** Every scene to show with a box: what OBS has, then what was chosen and OBS does not have. */
export function sceneRows(chosen, scenes) {
    const wanted = new Set((chosen || []).map(same));
    const known = new Set((scenes || []).map(same));
    return [
        ...(scenes || []).map((name) => ({ name, chosen: wanted.has(same(name)), missing: false })),
        ...(chosen || []).filter((name) => !known.has(same(name)))
            .map((name) => ({ name, chosen: true, missing: true })),
    ];
}

export function withScene(chosen, name, wanted) {
    const rest = (chosen || []).filter((other) => same(other) !== same(name));
    return wanted && name.trim() ? [...rest, name.trim()] : rest;
}

/** What is at stake, in words. Null points are points nobody has read yet. */
export function stakes(payout) {
    if (payout.points == null) return t('director.twitchHasNotSaidYet');
    const winner = payout.outcomes.find((o) => o.id === payout.outcome_id);
    const people = winner?.people || 0;
    const exact = (n) => n.toLocaleString(locale());
    return t('director.stakes', {
        points: t('director.points', { count: payout.points, points: exact(payout.points) }),
        winning: exact(winner?.points || 0),
        people: t('director.people', { count: people }),
    });
}
