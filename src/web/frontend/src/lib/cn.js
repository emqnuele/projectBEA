import { t } from '../i18n/index.js';

/** Joins class names, dropping anything falsy. */
export function cn(...parts) {
    return parts.filter(Boolean).join(' ');
}

/** The colour and label every event category carries, wherever it is shown. */
export const FLUX = {
    input: { get label() { return t('cn.in'); }, color: 'var(--flux-in)', get name() { return t('cn.perception'); } },
    thought: { get label() { return t('cn.think'); }, color: 'var(--flux-think)', get name() { return t('cn.thought'); } },
    output: { get label() { return t('cn.out'); }, color: 'var(--flux-out)', get name() { return t('cn.speech'); } },
    skill: { get label() { return t('cn.act'); }, color: 'var(--flux-act)', get name() { return t('cn.action'); } },
    tool: { get label() { return t('cn.tool'); }, color: 'var(--flux-tool)', get name() { return t('cn.toolCall'); } },
    error: { get label() { return t('cn.fail'); }, color: 'var(--flux-err)', get name() { return t('cn.error'); } },
    system: { get label() { return t('cn.sys'); }, color: 'var(--flux-mute)', get name() { return t('cn.system'); } },
};

export function fluxOf(event) {
    if (!event) return FLUX.system;
    if (event.source === 'cost') return { label: t('cn.cost'), color: 'var(--flux-cost)', name: t('common.cost') };
    if (event.source === 'dream') return { label: t('cn.dream'), color: 'var(--flux-think)', name: t('cn.dream2') };
    if (event.source === 'attention') {
        // one event is a whole turn: it wears the strongest thing she did in it
        const verdicts = event.metadata?.verdicts || [];
        const some = (reaction) => verdicts.some((verdict) => verdict.reaction === reaction);
        if (some('react')) return { label: t('cn.wake'), color: 'var(--flux-out)', name: t('cn.wokeHer') };
        if (some('note')) return { label: t('cn.note'), color: 'var(--flux-in)', name: t('cn.noted') };
        if (some('drop')) return { label: t('cn.drop'), color: 'var(--flux-mute)', name: t('cn.ignored') };
    }
    return FLUX[event.category] || FLUX.system;
}
