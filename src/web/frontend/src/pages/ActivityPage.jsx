import React, { useCallback, useMemo, useRef, useState } from 'react';
import { Brain, Copy, Download, Pause, Play, Search, Terminal, X } from 'lucide-react';
import { cn, fluxOf } from '../lib/cn';
import { clockTime, compact } from '../lib/format';
import { FILTERS, countByFilter, filterEvents } from '../lib/activity';
import { TURN_FILTERS, filterTurns, seconds, turnText, turnsOf, typicalMs } from '../lib/turns';
import { useBrain } from '../state/BrainProvider';
import { useToast } from '../state/ToastProvider';
import { AttentionFlux } from '../components/AttentionFlux';
import { Between, TurnCard } from '../components/activity/TurnCard';
import { EventRow } from '../components/activity/EventRow';
import { Glass } from '../components/glass/Glass';
import { Button, IconButton, Segmented } from '../components/ui/controls';
import { EmptyState } from '../components/ui/feedback';
import { CountUp } from '../components/motion/effects';
import { t } from '../i18n/index.js';

const DEFAULT_OFF = ['attention'];
const CHART_BARS = 96;

export default function ActivityPage() {
    const { events, streaming } = useBrain();
    const toast = useToast();

    const [view, setView] = useState('turns');
    const [kind, setKind] = useState('all');
    const [off, setOff] = useState(DEFAULT_OFF);
    const [query, setQuery] = useState('');
    const [opened, setOpened] = useState(null);
    // the lines as they were when the feed was frozen; filters and search still work on them
    const [frozen, setFrozen] = useState(null);
    const paused = frozen !== null;
    const source = frozen || events;
    const telling = view === 'turns';

    const turns = useMemo(() => turnsOf(source), [source]);
    const shownTurns = useMemo(() => filterTurns(turns, kind, query), [turns, kind, query]);
    const shownEvents = useMemo(() => filterEvents(source, off, query), [source, off, query]);
    const counts = useMemo(() => countByFilter(source), [source]);
    const shown = telling ? shownTurns : shownEvents;
    const total = telling ? turns.length : source.length;

    const errors = useMemo(() => events.filter((e) => e.category === 'error').length, [events]);
    const cost = useMemo(() => events.find((e) => e.source === 'cost'), [events]);

    const cards = useRef(new Map());
    // from a bar of the chart to the turn it was part of, whatever was hiding it
    const goTo = useCallback((id) => {
        setView('turns');
        setKind('all');
        setQuery('');
        setOpened(id);
        requestAnimationFrame(() => requestAnimationFrame(() => {
            const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
            cards.current.get(id)?.scrollIntoView({ block: 'nearest', behavior: still ? 'auto' : 'smooth' });
        }));
    }, []);

    const logText = () => (telling
        ? [...shownTurns].reverse().map(turnText).join('\n\n')
        : [...shownEvents].reverse()
            .map((e) => `${clockTime(e.timestamp)}\t${fluxOf(e).label}\t${e.source}\t${e.message}`)
            .join('\n'));

    const copyLog = () => {
        const text = logText();
        const written = navigator.clipboard?.writeText(text)
            ?? Promise.reject(new Error(t('activity.noClipboard')));
        written.then(() => toast.success(t('activity.linesCopied', { count: text.split('\n').length })))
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
        // on a phone the whole page scrolls: a list in what is left under the chart is a slot
        <div className="flex h-full flex-col gap-2.5 max-lg:overflow-y-auto short:overflow-y-auto">
            <div className="grid shrink-0 gap-2.5 lg:grid-cols-[1fr_auto]">
                <Glass quiet className="rounded-b3 p-4">
                    <div className="mb-3 flex items-start gap-2.5">
                        <Brain size={14} className="mt-0.5 shrink-0 text-faint" />
                        <div className="flex flex-1 flex-wrap items-baseline gap-x-2.5">
                            <h2 className="font-display text-[13px] font-semibold text-text">{t('activity.attentionGate')}</h2>
                            <p className="text-[12px] leading-snug text-faint">{t('activity.everyPerceptionAndTheVerdict')}</p>
                        </div>
                    </div>
                    <AttentionFlux turns={turns} count={CHART_BARS} size="lg" selected={telling ? opened : null} onPick={goTo} />
                </Glass>

                <Glass quiet className="grid grid-cols-3 content-center gap-x-6 gap-y-4 rounded-b3 p-4 lg:w-64 lg:grid-cols-2">
                    <Vital label={t('activity.turns')} value={<CountUp value={turns.filter((turn) => !turn.loose).length} />} />
                    <Vital label={t('activity.typicalTime')} value={seconds(typicalMs(turns))} />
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

            <Glass quiet className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-b3 max-lg:min-h-fit max-lg:flex-none short:min-h-fit short:flex-none">
                <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2.5">
                    <Segmented
                        size="sm"
                        value={view}
                        onChange={setView}
                        options={[{ value: 'turns', label: t('activity.turns') }, { value: 'log', label: t('activity.log') }]}
                    />
                    <span className="mx-1 h-4 w-px bg-[color:var(--line)] max-sm:hidden" />

                    {telling ? (
                        <div className="flex flex-wrap gap-1">
                            {TURN_FILTERS.map((filter) => (
                                <button
                                    key={filter.id}
                                    onClick={() => setKind(filter.id)}
                                    aria-pressed={kind === filter.id}
                                    className={cn(
                                        'rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-colors',
                                        kind === filter.id ? 'border-line-strong bg-fill-3 text-text' : 'border-line text-faint hover:text-dim',
                                    )}
                                >
                                    {filter.label}
                                </button>
                            ))}
                        </div>
                    ) : (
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
                    )}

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
                            icon={telling ? Brain : Terminal}
                            title={events.length === 0 ? t('activity.nothingYet') : t('activity.eventsAllFilteredOut', { count: source.length })}
                        >
                            {events.length === 0 ? t('activity.eventsLandHereTheMoment') : t('activity.turnAFilterBackOn')}
                            {events.length > 0 && (
                                <span className="mt-4 block">
                                    <Button size="sm" variant="outline" onClick={() => { setQuery(''); setOff([]); setKind('all'); }}>
                                        {t('activity.showEverything')}
                                    </Button>
                                </span>
                            )}
                        </EmptyState>
                    ) : telling ? shownTurns.map((turn) => (turn.loose
                        ? <Between key={turn.id} turn={turn} />
                        : (
                            <TurnCard
                                key={turn.id}
                                turn={turn}
                                open={opened === turn.id}
                                onToggle={() => setOpened((was) => (was === turn.id ? null : turn.id))}
                                cardRef={(node) => {
                                    if (node) cards.current.set(turn.id, node);
                                    else cards.current.delete(turn.id);
                                }}
                            />
                        ))) : shownEvents.map((event) => <EventRow key={event.id} event={event} />)}
                </div>

                <div className="flex items-center justify-between gap-3 border-t border-line px-3 py-2 font-mono text-[11px] text-faint">
                    <span>{t('activity.shownOf', { count: shown.length, total })}</span>
                    {paused
                        ? <span style={{ color: 'var(--vital)' }}>{t('activity.frozenNewEventsAreStill')}</span>
                        : <span>{streaming ? t('activity.live') : t('activity.polling')}</span>}
                </div>
            </Glass>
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
