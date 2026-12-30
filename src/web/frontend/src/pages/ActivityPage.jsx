import React, { useMemo, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { Brain, Copy, Download, Pause, Play, Search, Terminal, X } from 'lucide-react';
import { cn, fluxOf } from '../lib/cn';
import { clockTime, compact } from '../lib/format';
import { eventLine } from '../lib/modelError';
import { FILTERS, countByFilter, filterEvents } from '../lib/activity';
import { useBrain } from '../state/BrainProvider';
import { useToast } from '../state/ToastProvider';
import { AttentionFlux } from '../components/AttentionFlux';
import { Glass } from '../components/glass/Glass';
import { Button, IconButton } from '../components/ui/controls';
import { EmptyState } from '../components/ui/feedback';
import { CountUp } from '../components/motion/effects';
import { t } from '../i18n/index.js';

const DEFAULT_OFF = ['attention'];

export default function ActivityPage() {
    const { events, streaming } = useBrain();
    const toast = useToast();

    const [off, setOff] = useState(DEFAULT_OFF);
    const [query, setQuery] = useState('');
    // the lines as they were when the feed was frozen; filters and search still work on them
    const [frozen, setFrozen] = useState(null);
    const paused = frozen !== null;

    const source = frozen || events;
    const shown = useMemo(() => filterEvents(source, off, query), [source, off, query]);
    const counts = useMemo(() => countByFilter(source), [source]);

    const errors = useMemo(() => events.filter((e) => e.category === 'error').length, [events]);
    const cost = useMemo(() => events.find((e) => e.source === 'cost'), [events]);

    const logText = () => [...shown].reverse()
        .map((e) => `${clockTime(e.timestamp)}\t${fluxOf(e).label}\t${e.source}\t${e.message}`)
        .join('\n');

    const copyLog = () => {
        const written = navigator.clipboard?.writeText(logText())
            ?? Promise.reject(new Error(t('activity.noClipboard')));
        written.then(() => toast.success(t('activity.linesCopied', { count: shown.length })))
            .catch(() => toast.error(t('activity.couldNotCopyTheLog'), t('activity.saveItToAFile')));
    };

    const saveLog = () => {
        const url = URL.createObjectURL(new Blob([logText()], { type: 'text/plain' }));
        const link = document.createElement('a');
        link.href = url;
        link.download = 'bea-activity.log';
        link.click();
        URL.revokeObjectURL(url);
    };

    return (
        <div className="flex h-full flex-col gap-2.5">
            <div className="grid shrink-0 gap-2.5 lg:grid-cols-[1fr_auto]">
                <Glass quiet className="rounded-b3 p-4">
                    <div className="mb-3 flex items-center gap-2.5">
                        <Brain size={14} className="shrink-0 text-faint" />
                        <div className="flex flex-1 flex-wrap items-baseline gap-x-2.5">
                            <h2 className="font-display text-[13px] font-semibold text-text">{t('activity.attentionGate')}</h2>
                            <p className="text-[12px] leading-snug text-faint">
                                {t('activity.everyPerceptionAndTheVerdict')}
                            </p>
                        </div>
                    </div>
                    <AttentionFlux count={96} size="lg" />
                </Glass>

                <Glass quiet className="grid grid-cols-3 gap-3 rounded-b3 p-4 lg:w-64 lg:grid-cols-1">
                    <Vital label={t('activity.events')} value={<CountUp value={events.length} />} />
                    <Vital
                        label={t('activity.errors')}
                        value={<CountUp value={errors} />}
                        color={errors ? 'var(--flux-err)' : undefined}
                    />
                    <Vital
                        label={t('activity.session')}
                        value={cost ? `${compact(cost.metadata.session_tokens)} tok` : '—'}
                    />
                </Glass>
            </div>

            <Glass quiet className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-b3">
                <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2.5">
                    <span className="flex items-center gap-2 eyebrow text-faint">
                        <Terminal size={12} />
                        {streaming ? t('activity.live') : t('activity.polling')}
                    </span>

                    <span className="mx-1 h-4 w-px bg-[color:var(--line)]" />

                    <div className="flex flex-wrap gap-1">
                        {FILTERS.map((filter) => {
                            const on = !off.includes(filter.id);
                            return (
                                <button
                                    key={filter.id}
                                    onClick={() => setOff((prev) =>
                                        prev.includes(filter.id) ? prev.filter((id) => id !== filter.id) : [...prev, filter.id])}
                                    aria-pressed={on}
                                    className={cn(
                                        'flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium transition-colors',
                                        on ? 'text-text' : 'border-line text-faint',
                                    )}
                                    style={on ? {
                                        borderColor: `color-mix(in srgb, ${filter.color} 40%, transparent)`,
                                        background: `color-mix(in srgb, ${filter.color} 12%, transparent)`,
                                    } : undefined}
                                >
                                    <span className="h-1.5 w-1.5 rounded-full" style={{ background: on ? filter.color : 'var(--flux-mute)' }} />
                                    {filter.label}
                                    <span className="tnum font-mono text-faint">{counts[filter.id]}</span>
                                </button>
                            );
                        })}
                    </div>

                    <div className="ml-auto flex items-center gap-1.5">
                        <label className="relative">
                            <Search size={12} className="absolute left-2 top-1/2 -translate-y-1/2 text-faint" />
                            <input
                                value={query}
                                onChange={(e) => setQuery(e.target.value)}
                                placeholder={t('activity.filter')}
                                aria-label={t('activity.filterTheLog')}
                                className="w-28 rounded-b1 border border-line bg-fill py-1 pl-7 pr-6 text-[12px]
                                           text-text outline-none transition-all placeholder:text-faint
                                           focus:w-44"
                            />
                            {query && (
                                <button
                                    onClick={() => setQuery('')}
                                    aria-label={t('activity.clearFilter')}
                                    className="absolute right-1.5 top-1/2 -translate-y-1/2 text-faint hover:text-text"
                                >
                                    <X size={11} />
                                </button>
                            )}
                        </label>
                        <IconButton
                            label={paused ? t('activity.resumeTheFeed') : t('activity.freezeTheFeed')}
                            size="sm"
                            onClick={() => setFrozen((held) => (held ? null : events))}
                            variant={paused ? 'vital' : 'ghost'}
                        >
                            {paused ? <Play size={12} /> : <Pause size={12} />}
                        </IconButton>
                        <IconButton label={t('activity.copyTheseLines')} size="sm" onClick={copyLog} disabled={!shown.length}>
                            <Copy size={12} />
                        </IconButton>
                        <IconButton label={t('activity.saveTheseLinesToA')} size="sm" onClick={saveLog} disabled={!shown.length}>
                            <Download size={12} />
                        </IconButton>
                    </div>
                </div>

                <div className="min-h-0 flex-1 overflow-y-auto">
                    {shown.length === 0 ? (
                        <EmptyState
                            icon={Terminal}
                            title={events.length === 0 ? t('activity.nothingYet') : t('activity.eventsAllFilteredOut', { count: events.length })}
                        >
                            {events.length === 0
                                ? t('activity.eventsLandHereTheMoment')
                                : t('activity.turnAFilterBackOn')}
                            {events.length > 0 && (
                                <span className="mt-4 block">
                                    <Button size="sm" variant="outline" onClick={() => { setQuery(''); setOff([]); }}>
                                        {t('activity.showEverything')}
                                    </Button>
                                </span>
                            )}
                        </EmptyState>
                    ) : (
                        shown.map((event) => <EventRow key={event.id} event={event} />)
                    )}
                </div>

                <div className="flex items-center justify-between border-t border-line px-3 py-2 font-mono text-[11px] text-faint">
                    <span>{t('activity.shownOf', { count: shown.length, total: events.length })}</span>
                    {paused && <span style={{ color: 'var(--vital)' }}>{t('activity.frozenNewEventsAreStill')}</span>}
                </div>
            </Glass>
        </div>
    );
}

function EventRow({ event }) {
    const [open, setOpen] = useState(false);
    const flux = fluxOf(event);
    const line = eventLine(event);
    const metadata = Object.entries(
        line === event.message ? event.metadata || {} : { ...event.metadata, [t('activity.providerSaid')]: event.message },
    );

    return (
        // css, not a layout animation: hundreds of rows re-measured on every new line stutters
        <div className="rise border-b border-line last:border-0">
            <button
                onClick={() => metadata.length && setOpen((v) => !v)}
                className={cn(
                    'flex w-full items-start gap-3 px-3 py-2 text-left transition-colors hover:bg-fill',
                    !metadata.length && 'cursor-default',
                )}
            >
                <span className="tnum shrink-0 pt-px font-mono text-[11px] text-faint">
                    {clockTime(event.timestamp)}
                </span>
                <span
                    className="w-12 shrink-0 rounded px-1.5 py-0.5 text-center font-mono text-[11px] font-bold"
                    style={{ color: flux.color, background: `color-mix(in srgb, ${flux.color} 13%, transparent)` }}
                >
                    {flux.label}
                </span>
                <span className="min-w-0 flex-1 break-words font-mono text-[12px] leading-relaxed text-dim">
                    {line}
                </span>
                {metadata.length > 0 && (
                    <span className="shrink-0 font-mono text-[11px] text-faint">{t('activity.fields', { count: metadata.length })}</span>
                )}
            </button>

            <AnimatePresence>
                {open && (
                    <motion.dl
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: 'auto', opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        className="overflow-hidden bg-sunk px-3 pb-2.5 pl-[7.5rem]"
                    >
                        {metadata.map(([key, value]) => (
                            <div key={key} className="flex gap-3 border-b border-line py-1 last:border-0">
                                <dt className="w-28 shrink-0 font-mono text-[11px] text-faint">{key}</dt>
                                <dd className="min-w-0 flex-1 whitespace-pre-wrap break-words font-mono text-[10.5px] text-dim">
                                    {typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value)}
                                </dd>
                            </div>
                        ))}
                    </motion.dl>
                )}
            </AnimatePresence>
        </div>
    );
}

function Vital({ label, value, color }) {
    return (
        <div>
            <p className="eyebrow text-faint">{label}</p>
            <p className="font-display text-lg font-bold leading-tight" style={{ color: color || 'var(--text)' }}>
                {value}
            </p>
        </div>
    );
}
