/** A batch of live events, oldest first, put on top of a newest-first list. */
export function mergeBatch(list, batch, limit) {
    if (!batch.length) return list;
    return [...[...batch].reverse(), ...list].slice(0, limit);
}
