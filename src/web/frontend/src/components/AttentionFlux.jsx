import React, { useMemo, useState } from 'react';
import { cn } from '../lib/cn';
import { VERDICTS, placeOf, tallyOf, turnsOf, verdictsOf, whyLabel, wordsOf } from '../lib/turns';
import { useBrain } from '../state/BrainProvider';
import { t } from '../i18n/index.js';

/**
 * Everything that reached her, one bar each, watched live.
 *
 * Nothing is filtered out before she reads it, so the bar says two things: how
 * tall, how hard it pulled at her; what colour, what she did about it. The bars
 * of one turn stand together. Pointing at one, or walking to it with the arrows,
 * tells who it was and why it pulled.
 */
export function AttentionFlux({ turns: given, count = 56, size = 'md', selected, onPick, className }) {
    const { events } = useBrain();
    const turns = useMemo(() => given || turnsOf(events), [given, events]);
    const bars = useMemo(() => verdictsOf(turns, count), [turns, count]);
    const tally = useMemo(() => tallyOf(bars), [bars]);
    const [overId, setOver] = useState(null);

    const at = bars.findIndex((bar) => bar.perception === overId);
    const over = bars[at];
    const total = tally.react + tally.note + tally.drop;
    const height = size === 'lg' ? 104 : 64;

    const walk = (e) => {
        const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
        if (step && bars.length) {
            e.preventDefault();
            const from = at < 0 ? bars.length - (step < 0 ? 0 : 1) : at;
            setOver(bars[Math.min(bars.length - 1, Math.max(0, from + step))].perception);
        } else if (e.key === 'Enter' && over) {
            onPick?.(over.turn);
        }
    };

    return (
        <div className={cn('flex flex-col gap-2.5', className)}>
            <div
                className="relative overflow-hidden rounded-b2 border border-line bg-sunk px-3 pt-2.5"
                style={{ height: height + 12 }}
                role="group"
                tabIndex={bars.length ? 0 : -1}
                aria-label={t('activity.attentionGate')}
                onKeyDown={walk}
                onPointerLeave={() => setOver(null)}
                onBlur={() => setOver(null)}
            >
                {bars.length === 0 ? (
                    <span className="absolute inset-0 grid place-items-center text-faint">
                        <span className="eyebrow inline-block">{t('attentionFlux.nothingHasReachedHerYet')}</span>
                    </span>
                ) : (
                    <>
                        <span className="absolute inset-x-0 top-2.5 border-t border-dashed border-line" aria-hidden="true" />
                        <span className="absolute inset-x-0 border-t border-dashed border-line" style={{ top: 10 + height / 2 }} aria-hidden="true" />
                    </>
                )}
                <div className="relative flex h-full items-end justify-end">
                    {bars.map((bar, i) => {
                        const verdict = VERDICTS[bar.reaction];
                        const color = verdict?.color || 'var(--flux-think)';
                        const lit = bar.perception === overId || (!over && selected === bar.turn);
                        return (
                            <span
                                key={bar.perception}
                                onPointerEnter={() => setOver(bar.perception)}
                                onClick={() => { setOver(bar.perception); onPick?.(bar.turn); }}
                                className={cn(
                                    'flex h-full max-w-5 flex-1 items-end px-px transition-opacity duration-150',
                                    onPick && 'cursor-pointer',
                                    i > 0 && bars[i - 1].turn !== bar.turn && 'ml-1',
                                    (over || selected) && !lit && 'opacity-40',
                                )}
                                style={{ minWidth: 4 }}
                            >
                                <span
                                    className={cn('w-full rounded-t-[3px] transition-[height] duration-300', !verdict && 'animate-[bea-pulse_1.8s_ease-in-out_infinite]')}
                                    style={{
                                        height: Math.max(4, height * (bar.priority || 0)),
                                        background: color,
                                        boxShadow: bar.reaction === 'react' ? `0 0 10px color-mix(in srgb, ${color} 55%, transparent)` : 'none',
                                    }}
                                />
                            </span>
                        );
                    })}
                </div>
            </div>

            {/* one line, always there: the chart must not jump when it fills */}
            <div className="flex min-h-5 items-center gap-x-4 gap-y-1 text-[12px] max-sm:flex-wrap" aria-live="polite">
                {over ? <Pointed bar={over} /> : (
                    <>
                        {Object.entries(VERDICTS).map(([key, verdict]) => (
                            <span key={key} className="flex items-center gap-1.5 whitespace-nowrap text-dim">
                                <span className="h-2 w-2 rounded-full" style={{ background: verdict.color }} />
                                {verdict.label}
                                <span className="tnum font-mono text-faint">{tally[key]}</span>
                            </span>
                        ))}
                        {total > 0 && (
                            <span className="tnum ml-auto whitespace-nowrap font-mono text-faint">
                                {t('attentionFlux.wokeHer2', { value: Math.round((tally.react / total) * 100) })}
                            </span>
                        )}
                    </>
                )}
            </div>
        </div>
    );
}

function Pointed({ bar }) {
    const verdict = VERDICTS[bar.reaction];
    return (
        <>
            <span className="flex shrink-0 items-center gap-1.5 text-dim">
                <span className="h-2 w-2 rounded-full" style={{ background: verdict?.color || 'var(--flux-think)' }} />
                {verdict?.label || t('activity.outcomeLive')}
            </span>
            <span className="min-w-0 flex-1 truncate text-text">
                <span className="text-faint">{[placeOf(bar.surface), bar.who].filter(Boolean).join(' · ')}</span>{' '}
                {wordsOf(bar)}
            </span>
            <span className="tnum max-w-[45%] shrink-0 truncate font-mono text-[11px] text-faint">
                {Math.round((bar.priority || 0) * 100)}%{bar.why?.length > 0 && ` · ${whyLabel(bar.why[0])}`}
            </span>
        </>
    );
}
