import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowDown, Check, ChevronDown, Copy } from 'lucide-react';
import { cn } from '../lib/cn';
import { clockTime } from '../lib/format';
import { dayLabel } from '../lib/days';
import { EmptyState, Spinner } from '../components/ui/feedback';
import { modelError } from '../lib/modelError';
import { cutParts } from './talk';

const OPENERS = [
    'What are you doing right now?',
    'Who have you been talking to today?',
    'What do you want to do on stream?',
];

const NEAR_BOTTOM = 120;

export default function Transcript({ items, loaded, name, thinking, onOpener, onRetry, empty, below, work, dated = false }) {
    const scroller = useRef(null);
    const [pinned, setPinned] = useState(true);

    useEffect(() => {
        // streamed words arrive many times a second, so no smooth scrolling here
        // with nothing said, the way in is at the top and stays in view
        if (pinned && items.length && scroller.current) scroller.current.scrollTop = scroller.current.scrollHeight;
    }, [items, thinking, pinned]);

    const onScroll = () => {
        const node = scroller.current;
        setPinned(!items.length || node.scrollHeight - node.scrollTop - node.clientHeight < NEAR_BOTTOM);
    };

    const waitingOnHer = thinking && items[items.length - 1]?.who === 'you';

    return (
        <div className="relative min-h-0 flex-1">
            <div ref={scroller} onScroll={onScroll} className="h-full overflow-y-auto px-3 py-4 sm:px-4">
                {!loaded && <div className="flex justify-center py-10"><Spinner /></div>}

                {loaded && items.length === 0 && (empty || (
                    <EmptyState
                        title="Nothing said yet"
                        className="!py-3"
                        action={(
                            <div className="flex flex-wrap justify-center gap-2">
                                {OPENERS.map((opener) => (
                                    <button
                                        key={opener}
                                        onClick={() => onOpener(opener)}
                                        className="rounded-full border border-line px-3 py-1.5 text-xs text-dim transition-colors hover:border-line-strong hover:text-text"
                                    >
                                        {opener}
                                    </button>
                                ))}
                            </div>
                        )}
                    >
                        This is your private line to {name}. Type, or hold the microphone.
                    </EmptyState>
                ))}

                {loaded && items.length === 0 && below}

                <ol className="flex flex-col gap-3" aria-live="polite" aria-relevant="additions">
                    {items.map((item, index) => {
                        const before = items[index - 1];
                        const newSitting = item.sessionId && before?.sessionId && item.sessionId !== before.sessionId;
                        const day = dated && item.ts ? dayLabel(item.ts) : '';
                        const newDay = day && day !== (before?.ts ? dayLabel(before.ts) : '');
                        return (
                            <React.Fragment key={item.key}>
                                {newDay && (
                                    <li className="flex items-center gap-3 py-1 text-[11px] text-faint">
                                        <span className="h-px flex-1 bg-line" />
                                        {day}
                                        <span className="h-px flex-1 bg-line" />
                                    </li>
                                )}
                                {newSitting && (
                                    <li className="flex items-center gap-3 py-1 text-[11px] text-faint">
                                        <span className="h-px flex-1 bg-line" />
                                        New conversation
                                        <span className="h-px flex-1 bg-line" />
                                    </li>
                                )}
                                <li className={cn('flex flex-col', item.who === 'you' ? 'items-end' : item.who === 'her' ? 'items-start' : 'items-center')}>
                                    {item.who === 'note'
                                        ? <Note item={item} name={name} />
                                        : <Bubble item={item} name={name} onRetry={onRetry} stamped={dated} />}
                                </li>
                                {work?.get(item.key) && <li><Work entries={work.get(item.key)} /></li>}
                            </React.Fragment>
                        );
                    })}
                </ol>

                {waitingOnHer && (
                    <p role="status" className="mt-3 flex items-end gap-[3px] px-1" aria-label={`${name} is thinking`}>
                        {[0, 1, 2].map((i) => (
                            <span
                                key={i}
                                className="h-3 w-[3px] origin-bottom rounded-full"
                                style={{ background: 'var(--flux-think)', animation: `bea-bar 1s ease-in-out ${i * 0.14}s infinite` }}
                            />
                        ))}
                    </p>
                )}
            </div>

            {!pinned && (
                <button
                    onClick={() => setPinned(true)}
                    className="glass-quiet absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-1.5 rounded-full px-3 py-1.5 text-[11px] font-medium text-dim"
                >
                    <ArrowDown size={12} /> Jump to the latest
                </button>
            )}
        </div>
    );
}

function Work({ entries }) {
    return (
        <ul className="flex flex-col gap-1">
            {entries.map((entry) => (
                <li key={entry.id}>
                    <details className="text-[11px] text-faint">
                        <summary
                            className="inline-flex cursor-pointer list-none items-center gap-1.5 rounded-full border border-line px-2.5 py-1 hover:text-text"
                            style={entry.kind === 'lost' ? { color: 'var(--flux-err)' } : undefined}
                        >
                            {entry.label}
                            <ChevronDown size={11} aria-hidden="true" />
                        </summary>
                        <p className="mt-1 whitespace-pre-wrap break-words rounded-b2 border border-line bg-sunk px-3 py-2 text-dim">
                            {entry.detail || 'Nothing more was reported.'}
                        </p>
                    </details>
                </li>
            ))}
        </ul>
    );
}

function Note({ item, name }) {
    if (item.kind === 'trouble') return <Trouble text={item.text} />;
    return (
        <p className="rounded-full border border-line px-3 py-1 text-[11px] text-faint">
            {item.kind === 'asleep' ? `${name} is asleep and did not hear that.`
                : item.kind === 'silence' ? `${name} heard it and chose not to answer.`
                    : item.text}
        </p>
    );
}

function Trouble({ text }) {
    const found = modelError(text);
    const link = found?.link || { to: '/dashboard/maintenance', label: 'Check the engine' };

    return (
        <div
            className="w-full rounded-b2 border px-3 py-2 text-[12px]"
            style={{ borderColor: 'color-mix(in srgb, var(--flux-err) 34%, transparent)' }}
        >
            <p className="break-words font-semibold" style={{ color: 'var(--flux-err)' }}>{found?.title || text}</p>
            {found?.hint && <p className="mt-0.5 break-words text-dim">{found.hint}</p>}
            <Link to={link.to} className="mt-1 inline-block font-semibold text-text underline underline-offset-2">{link.label}</Link>
            {found && (
                <details className="mt-1 text-[11px] text-faint">
                    <summary className="cursor-pointer">What the provider said</summary>
                    <p className="mt-1 break-words font-mono text-[10.5px]">{found.raw}</p>
                </details>
            )}
        </div>
    );
}

function Bubble({ item, name, onRetry, stamped }) {
    const [copied, setCopied] = useState(false);
    const mine = item.who === 'you';
    const failed = item.phase === 'failed';
    const cut = item.phase === 'cut' ? cutParts(item) : null;

    const copy = async () => {
        await navigator.clipboard?.writeText(item.text || '');
        setCopied(true);
        setTimeout(() => setCopied(false), 1600);
    };

    return (
        <div className={cn('group flex max-w-[88%] flex-col gap-1', mine ? 'items-end' : 'items-start')}>
            <div
                className={cn(
                    'rounded-b3 px-3.5 py-2 text-[13.5px] leading-relaxed',
                    mine ? 'rounded-br-md bg-text text-bg' : 'rounded-bl-md border border-line bg-fill-2 text-text',
                    (item.phase === 'sending' || item.phase === 'transcribing') && 'opacity-60',
                )}
                style={failed ? { background: 'color-mix(in srgb, var(--flux-err) 12%, transparent)', color: 'var(--flux-err)' } : undefined}
            >
                <p className="whitespace-pre-wrap break-words">
                    {item.phase === 'transcribing' ? 'Writing down what you said'
                        : cut ? <>{cut.heard}<span className="text-faint">{cut.unheard}</span></>
                            : item.text}
                    {item.phase === 'writing' && (
                        <span aria-hidden="true" className="ml-0.5 inline-block h-[1em] w-[2px] translate-y-[2px] animate-pulse bg-current" />
                    )}
                </p>
            </div>

            <div className={cn('flex items-center gap-2 px-1 text-[10.5px] text-faint', mine && 'flex-row-reverse')}>
                {failed && (
                    <>
                        <span style={{ color: 'var(--flux-err)' }}>Not sent: {item.error}</span>
                        {item.text && <button onClick={() => onRetry(item.text)} className="font-semibold text-text">Try again</button>}
                    </>
                )}
                {cut && <span>Cut off here. The faded part was not heard.</span>}
                {item.voiced === false && (
                    <span>
                        No sound came out. <Link to="/dashboard/settings/voice" className="underline underline-offset-2">Check {name}&apos;s voice</Link>
                    </span>
                )}
                <span className={cn('tnum', !stamped && 'opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100')}>
                    {clockTime(item.ts)}
                    {item.mood ? `, ${item.mood}` : ''}
                </span>
                {item.text && !failed && (
                    <button
                        onClick={copy}
                        aria-label="Copy this message"
                        className="opacity-0 transition-opacity hover:text-text focus-visible:opacity-100 group-hover:opacity-100 pointer-coarse:-m-2 pointer-coarse:p-2 pointer-coarse:opacity-100"
                    >
                        {copied ? <Check size={11} /> : <Copy size={11} />}
                    </button>
                )}
            </div>
        </div>
    );
}
