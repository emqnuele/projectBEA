/** A batch of live events, oldest first, put on top of a newest-first list. */
export function mergeBatch(list, batch, limit) {
    if (!batch.length) return list;
    return [...[...batch].reverse(), ...list].slice(0, limit);
}

/** Whether two flat snapshots say the same, whatever `field` does. */
export function sameBut(field, a, b) {
    if (!a || !b) return a === b;
    return JSON.stringify({ ...a, [field]: 0 }) === JSON.stringify({ ...b, [field]: 0 });
}
