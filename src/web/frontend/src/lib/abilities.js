/** The abilities page, in the order somebody looks for things. */
export const ABILITY_GROUPS = [
    { title: 'Where she talks', keys: ['speak', 'discord', 'telegram', 'twitch', 'youtube'] },
    { title: 'What she does', keys: ['minecraft', 'screen', 'director', 'web', 'monologue', 'donations'] },
    { title: 'What she remembers', keys: ['memory', 'social_memory', 'dream'] },
];

/** `skills` from the engine as groups of `[name, runtime]`, with nothing left out. */
export function grouped(skills) {
    const placed = new Set(ABILITY_GROUPS.flatMap((g) => g.keys));
    const strangers = Object.keys(skills).filter((key) => !placed.has(key));
    return ABILITY_GROUPS
        .map((group, i) => ({
            title: group.title,
            // an ability this page has never heard of is still something she does
            entries: [...group.keys, ...(i === 1 ? strangers : [])]
                .filter((key) => skills[key])
                .map((key) => [key, skills[key]]),
        }))
        .filter((group) => group.entries.length > 0);
}

/** What choosing a preset would change, against what is on right now. */
export function presetChanges(preset, skills) {
    const on = (preset.on || []).filter((key) => !skills[key]?.enabled);
    const off = (preset.off || []).filter((key) => skills[key]?.enabled);
    return { on, off };
}
