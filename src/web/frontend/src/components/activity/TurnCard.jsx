import React, { useEffect, useState } from 'react';
import {
    AlertTriangle, Bot, ChevronDown, CircleSlash, Hand, Lightbulb, MessageCircle, Moon, Sparkles, Undo2, Wrench,
} from 'lucide-react';
import { cn } from '../../lib/cn';
import { clockTime, compact } from '../../lib/format';
import { eventLine } from '../../lib/modelError';
import { OUTCOMES, VERDICTS, inOrder, placeOf, seconds, whyLabel, wordsOf } from '../../lib/turns';
import { Badge } from '../ui/feedback';
import { t } from '../../i18n/index.js';

const ICONS = {
    live: Sparkles, answered: MessageCircle, acted: Hand, silent: CircleSlash, asleep: Moon,
    unheard: AlertTriangle, failed: AlertTriangle, cut: CircleSlash,
};

const STEPS = {
    thought: { icon: Lightbulb, color: 'var(--flux-think)' },
    said: { icon: MessageCircle, color: 'var(--flux-out)' },
    tool: { icon: Wrench, color: 'var(--flux-tool)' },
    held: { icon: Undo2, color: 'var(--flux-mute)' },
    note: { icon: Bot, color: 'var(--flux-act)' },
    error: { icon: AlertTriangle, color: 'var(--flux-err)' },
};

// what a closed card shows of a busy turn
const READ_SHOWN = 3;

/** One turn: what reached her, what went through her mind, what she did, what it took. */
export function TurnCard({ turn, open, onToggle, cardRef }) {
    const outcome = OUTCOMES[turn.outcome] || OUTCOMES.cut;
    const Icon = ICONS[turn.outcome] || CircleSlash;
    const read = inOrder(open ? turn.read : turn.read.slice(0, READ_SHOWN));
    const hidden = turn.read.length - read.length;
    const places = [...new Set(turn.read.map((item) => placeOf(item.surface)))];

    return (
        <article ref={cardRef} className={cn('rise scroll-mt-2 border-b border-line transition-colors last:border-0', open && 'bg-fill')}>
            <button
                type="button"
                onClick={onToggle}
                aria-expanded={open}
                className="flex w-full items-center gap-2.5 px-4 pb-1 pt-3 text-left"
            >
                <span
                    className={cn('grid h-6 w-6 shrink-0 place-items-center rounded-full', turn.outcome === 'live' && 'animate-[bea-pulse_1.8s_ease-in-out_infinite]')}
                    style={{ color: outcome.color, background: `color-mix(in srgb, ${outcome.color} 14%, transparent)` }}
                >
                    <Icon size={12} />
                </span>
                <span className="min-w-0 truncate text-[13px] font-semibold text-text">
                    {places.length ? places.join(', ') : t('activity.herOwnThoughts')}
                </span>
                <Badge color={outcome.color}>{outcome.label}</Badge>
                <span className="tnum ml-auto flex shrink-0 items-center gap-3 font-mono text-[11px] text-faint">
                    {turn.outcome === 'live' ? <Elapsed since={turn.start} /> : turn.ms !== null && <span>{seconds(turn.ms)}</span>}
                    {turn.tokens > 0 && <span className="max-sm:hidden">{compact(turn.tokens)} tok</span>}
                    <span>{clockTime(turn.start)}</span>
                    <ChevronDown size={13} className={cn('transition-transform duration-200', open && 'rotate-180')} />
                </span>
            </button>

            <div className="space-y-1.5 pb-3.5 pl-[3.125rem] pr-4">
                {read.map((item) => <Heard key={item.perception} item={item} open={open} />)}
                {hidden > 0 && (
                    <button type="button" onClick={onToggle} className="text-[12px] text-faint hover:text-text">
                        {t('activity.moreLines', { count: hidden })}
                    </button>
                )}
                {turn.steps.map((step) => <Step key={step.id} step={step} since={turn.start} open={open} />)}
                {turn.reason && turn.outcome !== 'answered' && (
                    <p className="text-[12.5px] italic leading-relaxed text-dim">{turn.reason}</p>
                )}
                {open && <Took turn={turn} />}
            </div>
        </article>
    );
}

function Heard({ item, open }) {
    const verdict = VERDICTS[item.reaction];
    return (
        <div>
            <div className="flex items-baseline gap-2 text-[13px] leading-relaxed">
                {verdict && (
                    <span
                        className="h-1.5 w-1.5 shrink-0 -translate-y-0.5 rounded-full"
                        style={{ background: verdict.color }}
                        title={verdict.label}
                    />
                )}
                <p className={cn('min-w-0 flex-1 break-words', !open && 'line-clamp-2', item.reaction === 'react' || !verdict ? 'text-text' : 'text-dim')}>
                    {item.who && <span className="mr-1.5 font-semibold">{item.who}</span>}
                    {wordsOf(item)}
                </p>
            </div>
            {open && item.priority !== undefined && (
                <div className="mb-1 mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 pl-3.5 text-[11px] text-faint">
                    <span className="h-1 w-14 overflow-hidden rounded-full bg-fill-3" aria-hidden="true">
                        <span className="block h-full rounded-full" style={{ width: `${item.priority * 100}%`, background: verdict?.color || 'var(--flux-think)' }} />
                    </span>
                    <span className="tnum font-mono">{Math.round(item.priority * 100)}%</span>
                    {item.why?.map((why) => (
                        <span key={why} className="rounded-full border border-line px-1.5 py-px">{whyLabel(why)}</span>
                    ))}
                    {verdict && <span>{verdict.label}</span>}
                </div>
            )}
        </div>
    );
}

function Step({ step, since, open }) {
    const { icon: Icon, color } = STEPS[step.kind];
    const said = step.kind === 'said';
    const text = step.kind === 'error' ? eventLine({ ...step.event, message: step.text }) : step.text;
    const args = Object.entries(step.event.metadata?.arguments || {});
    return (
        <div className="flex items-start gap-2">
            <Icon size={12} className="mt-1 shrink-0" style={{ color }} />
            <div
                className={cn('min-w-0', said ? 'max-w-2xl rounded-b2 rounded-tl-[4px] border px-3 py-1.5' : 'flex-1')}
                style={said ? { borderColor: 'color-mix(in srgb, var(--vital) 26%, transparent)', background: 'var(--vital-soft)' } : undefined}
            >
                {step.kind !== 'thought' && step.label && (
                    <span className={cn('text-[11.5px] font-medium', said ? 'block text-faint' : 'mr-1.5 text-dim')}>{step.label}</span>
                )}
                {open && step.kind === 'tool' && args.length > 0 && (
                    <span className="block break-words font-mono text-[11px] text-faint">
                        {args.map(([key, value]) => `${key}: ${typeof value === 'object' ? JSON.stringify(value) : value}`).join('  ')}
                    </span>
                )}
                <span
                    className={cn(
                        'whitespace-pre-wrap break-words text-[12.5px] leading-relaxed',
                        said ? 'text-[13px] text-text' : 'text-dim',
                        step.kind === 'thought' && 'italic',
                        step.kind === 'held' && 'line-through decoration-[color:var(--line-strong)]',
                        !open && !said && 'line-clamp-2',
                    )}
                    style={step.kind === 'error' ? { color } : undefined}
                >
                    {text}
                </span>
            </div>
            {open && (
                <span className="tnum ml-auto shrink-0 pt-0.5 font-mono text-[11px] text-faint">+{seconds(Math.max(0, step.ts - since) * 1000)}</span>
            )}
        </div>
    );
}

function Took({ turn }) {
    const facts = [
        turn.calls !== null && t('activity.modelCalls', { count: turn.calls }),
        turn.tokens > 0 && `${compact(turn.tokens)} tok`,
        turn.cost?.cached_tokens > 0 && t('activity.fromCache', { value: Math.round((turn.cost.cached_tokens / turn.cost.prompt_tokens) * 100) }),
        turn.cost?.reasoning_tokens > 0 && t('activity.reasoningTokens', { value: compact(turn.cost.reasoning_tokens) }),
        turn.outcome === 'answered' && turn.reason,
    ].filter(Boolean);
    return facts.length > 0 && <p className="border-t border-line pt-2 text-[11.5px] text-faint">{facts.join(' · ')}</p>;
}

function Elapsed({ since }) {
    const [now, setNow] = useState(since);
    useEffect(() => {
        const tick = () => setNow(Date.now() / 1000);
        tick();
        const timer = setInterval(tick, 200);
        return () => clearInterval(timer);
    }, []);
    return <span style={{ color: 'var(--vital)' }}>{seconds(Math.max(0, now - since) * 1000)}</span>;
}

/** Something that happened with no turn around it: a line, not a card. */
export function Between({ turn }) {
    const [step] = turn.steps;
    const [item] = turn.read;
    const Icon = step ? STEPS[step.kind].icon : MessageCircle;
    const color = step ? STEPS[step.kind].color : 'var(--flux-in)';
    return (
        <div className="rise flex items-start gap-2.5 border-b border-line px-4 py-2 text-[12px] text-faint last:border-0">
            <span className="grid h-5 w-6 shrink-0 place-items-center"><Icon size={12} style={{ color }} /></span>
            <span className="line-clamp-2 min-w-0 flex-1 break-words">
                {step ? eventLine(step.event) : <>{item.who && <b className="mr-1.5 font-semibold">{item.who}</b>}{wordsOf(item)}</>}
            </span>
            <span className="tnum shrink-0 pr-[1.55rem] font-mono text-[11px]">{clockTime(turn.start)}</span>
        </div>
    );
}
