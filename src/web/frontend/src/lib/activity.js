import { t } from '../i18n/index.js';

export const FILTERS = [
    { id: 'input', get label() { return t('activity.perceptions'); }, color: 'var(--flux-in)', match: (e) => e.category === 'input' && e.source !== 'attention' },
    { id: 'thought', get label() { return t('activity.thoughts'); }, color: 'var(--flux-think)', match: (e) => e.category === 'thought' },
    { id: 'output', get label() { return t('activity.speech'); }, color: 'var(--flux-out)', match: (e) => e.category === 'output' },
    { id: 'skill', get label() { return t('activity.actions'); }, color: 'var(--flux-act)', match: (e) => e.category === 'skill' },
    { id: 'tool', get label() { return t('activity.tools'); }, color: 'var(--flux-tool)', match: (e) => e.category === 'tool' },
    { id: 'error', get label() { return t('activity.errors'); }, color: 'var(--flux-err)', match: (e) => e.category === 'error' },
    { id: 'cost', get label() { return t('common.cost'); }, color: 'var(--flux-cost)', match: (e) => e.source === 'cost' },
    { id: 'attention', get label() { return t('activity.attention'); }, color: 'var(--flux-mute)', match: (e) => e.source === 'attention' },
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
