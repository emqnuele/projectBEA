export const FILTERS = [
    { id: 'input', label: 'Perceptions', color: 'var(--flux-in)', match: (e) => e.category === 'input' && e.source !== 'attention' },
    { id: 'thought', label: 'Thoughts', color: 'var(--flux-think)', match: (e) => e.category === 'thought' },
    { id: 'output', label: 'Speech', color: 'var(--flux-out)', match: (e) => e.category === 'output' },
    { id: 'skill', label: 'Actions', color: 'var(--flux-act)', match: (e) => e.category === 'skill' },
    { id: 'tool', label: 'Tools', color: 'var(--flux-tool)', match: (e) => e.category === 'tool' },
    { id: 'error', label: 'Errors', color: 'var(--flux-err)', match: (e) => e.category === 'error' },
    { id: 'cost', label: 'Cost', color: 'var(--flux-cost)', match: (e) => e.source === 'cost' },
    { id: 'attention', label: 'Attention', color: 'var(--flux-mute)', match: (e) => e.source === 'attention' },
];

export function filterEvents(events, off, query) {
    const active = FILTERS.filter((f) => !off.includes(f.id));
    const needle = query.trim().toLowerCase();
    return events.filter((event) => {
        if (!active.some((f) => f.match(event))) return false;
        if (!needle) return true;
        return Boolean(event.message?.toLowerCase().includes(needle)
            || event.source?.toLowerCase().includes(needle));
    });
}

export function countByFilter(events) {
    const counts = Object.fromEntries(FILTERS.map((f) => [f.id, 0]));
    for (const event of events) {
        for (const filter of FILTERS) {
            if (filter.match(event)) counts[filter.id] += 1;
        }
    }
    return counts;
}
