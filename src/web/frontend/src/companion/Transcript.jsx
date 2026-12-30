import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowDown, Check, ChevronDown, Copy } from 'lucide-react';
import { cn } from '../lib/cn';
import { clockTime } from '../lib/format';
import { dayLabel } from '../lib/days';
import { EmptyState, Spinner } from '../components/ui/feedback';
import { modelError } from '../lib/modelError';
import { placeName } from '../lib/dreams';
import { nameIn } from './saved';
import { cutParts } from './talk';
import { moodText } from '../i18n/engine.js';
import { t } from '../i18n/index.js';
import { Rich } from '../i18n/Rich';

const NEAR_BOTTOM = 120;

export default function Transcript({ items, loaded, name, thinking, onOpener, openers = [], onRetry, empty, below, work, onEarlier, earlierLabel, placed = false }) {
    const scroller = useRef(null);
    const [pinned, setPinned] = useState(true);

    // older lines go in above: what was being read stays where it was
    const was = useRef({});
    const first = items[0]?.key;
    useLayoutEffect(() => {
        const node = scroller.current;
        if (was.current.first && was.current.first !== first && items.some((i) => i.key === was.current.first)) {
            node.scrollTop += node.scrollHeight - was.current.height;
        }
        was.current = { first, height: node.scrollHeight };
    }, [items, first]);

    const [fetching, setFetching] = useState(false);
    const showEarlier = async () => {
        setPinned(false);
        setFetching(true);
        try {
            await onEarlier();
        } finally {
            setFetching(false);
        }
    };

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
                        title={t('transcript.saySomethingTo', { name })}
                        className="!py-3"
                        action={(
                            <div className="flex flex-wrap justify-center gap-2">
                                {openers.map((opener) => (
                                    <button
                                        key={opener}
                                        onClick={() => onOpener(opener)}
                                        disabled={!onOpener}
                                        className="rounded-full border border-line px-3 py-1.5 text-xs text-dim transition-colors hover:border-line-strong hover:text-text disabled:pointer-events-none disabled:opacity-50"
                                    >
                                        {opener}
                                    </button>
                                ))}
                            </div>
                        )}
                    >
                        {t('transcript.writeBelowOrHoldThe')}
                    </EmptyState>
                ))}

                {loaded && items.length === 0 && below}

                {loaded && onEarlier && items.length > 0 && (
                    <div className="mb-3 flex justify-center">
                        <button
                            onClick={showEarlier}
                            disabled={fetching}
                            className="rounded-full border border-line px-3 py-1.5 text-xs text-dim transition-colors hover:border-line-strong hover:text-text disabled:opacity-60"
                        >
                            {earlierLabel || t('transcript.earlierMessages')}
                        </button>
                    </div>
                )}

                <ol className="flex flex-col gap-3" aria-live="polite" aria-relevant="additions">
                    {items.map((item, index) => {
                        const before = items[index - 1];
                        const day = item.ts ? dayLabel(item.ts) : '';
                        // a chat that is all of today needs no date over it
                        const newDay = day && (before ? day !== dayLabel(before.ts) : placed || day !== t('common.today'));
                        const from = placed ? whereAndWho(item, before) : '';
                        return (
                            <React.Fragment key={item.key}>
                                {newDay && (
                                    <li className="flex items-center gap-3 py-1 text-[12px] text-faint">
                                        <span className="h-px flex-1 bg-line" />
                                        {day}
                                        <span className="h-px flex-1 bg-line" />
                                    </li>
                                )}
                                <li className={cn('flex flex-col', item.who === 'you' ? 'items-end' : item.who === 'her' ? 'items-start' : 'items-center')}>
                                    {from && <p className="mb-1 px-1 text-[11px] text-faint">{from}</p>}
                                    {item.who === 'note'
                                        ? <Note item={item} name={name} />
                                        : <Bubble item={item} name={name} onRetry={onRetry} stamped={placed} />}
                                </li>
                                {work?.get(item.key) && <li><Work entries={work.get(item.key)} /></li>}
                            </React.Fragment>
                        );
                    })}
                </ol>

                {waitingOnHer && (
                    <p role="status" className="mt-3 flex items-end gap-[3px] px-1" aria-label={t('transcript.isThinking', { name })}>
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
                    className="glass-quiet absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-1.5 rounded-full px-3 py-1.5 text-[12px] font-medium text-dim"
                >
                    <ArrowDown size={12} /> {t('transcript.jumpToTheLatest')}
                </button>
            )}
        </div>
    );
}

/** Said once over a run of lines: where they were, and who of the people there wrote them. */
function whereAndWho(item, before) {
    if (before && before.room === item.room && before.who === item.who && before.name === item.name) return '';
    const place = before?.room === item.room ? '' : placeName(item.room);
    return [item.who === 'you' ? nameIn(item) : '', place].filter(Boolean).join(' · ');
}

function Work({ entries }) {
    return (
        <ul className="flex flex-col gap-1">
            {entries.map((entry) => (
                <li key={entry.id}>
                    <details className="text-[12px] text-faint">
                        <summary
                            className="inline-flex cursor-pointer list-none items-center gap-1.5 rounded-full border border-line px-2.5 py-1 hover:text-text"
                            style={entry.kind === 'lost' ? { color: 'var(--flux-err)' } : undefined}
                        >
                            {entry.label}
                            <ChevronDown size={11} aria-hidden="true" />
                        </summary>
                        <p className="mt-1 whitespace-pre-wrap break-words rounded-b2 border border-line bg-sunk px-3 py-2 text-dim">
                            {entry.detail || t('transcript.nothingMoreWasReported')}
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
        <p className="rounded-full border border-line px-3 py-1 text-[12px] text-faint">
            {item.kind === 'asleep' ? t('transcript.isAsleepAndDidNot', { name })
                : item.kind === 'silence' ? t('transcript.heardItAndChoseNot', { name })
                    : item.text}
        </p>
    );
}

function Trouble({ text }) {
    const found = modelError(text);
    const link = found?.link || { to: '/dashboard/maintenance', label: t('transcript.checkTheEngine') };

    return (
        <div
            className="w-full rounded-b2 border px-3 py-2 text-[12px]"
            style={{ borderColor: 'color-mix(in srgb, var(--flux-err) 34%, transparent)' }}
        >
            <p className="break-words font-semibold" style={{ color: 'var(--flux-err)' }}>{found?.title || text}</p>
            {found?.hint && <p className="mt-0.5 break-words text-dim">{found.hint}</p>}
            <Link to={link.to} className="mt-1 inline-block font-semibold text-text underline underline-offset-2">{link.label}</Link>
            {found && (
                <details className="mt-1 text-[12px] text-faint">
                    <summary className="cursor-pointer">{t('transcript.whatTheProviderSaid')}</summary>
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
                    {item.phase === 'transcribing' ? t('transcript.writingDownWhatYouSaid')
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
                        <span style={{ color: 'var(--flux-err)' }}>{t('transcript.notSent', { error: item.error })}</span>
                        {item.text && onRetry && <button onClick={() => onRetry(item.text)} className="font-semibold text-text">{t('common.tryAgain')}</button>}
                    </>
                )}
                {cut && <span>{t('transcript.cutOffHereTheFaded')}</span>}
                {item.voiced === false && (
                    <span>
                        <Rich id="transcript.noSoundCameOutCheck" values={{ name }} tags={{ link: (text) => <Link to="/dashboard/settings/voice" className="underline underline-offset-2">{text}</Link> }} />
                    </span>
                )}
                <span className={cn('tnum', !stamped && 'opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100')}>
                    {clockTime(item.ts)}
                    {item.mood ? `, ${moodText(item.mood)}` : ''}
                </span>
                {item.text && !failed && (
                    <button
                        onClick={copy}
                        aria-label={t('transcript.copyThisMessage')}
                        className="opacity-0 transition-opacity hover:text-text focus-visible:opacity-100 group-hover:opacity-100 pointer-coarse:-m-2 pointer-coarse:p-2 pointer-coarse:opacity-100"
                    >
                        {copied ? <Check size={11} /> : <Copy size={11} />}
                    </button>
                )}
            </div>
        </div>
    );
}
