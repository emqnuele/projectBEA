import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { ChevronRight, Coins, X } from 'lucide-react';
import { api, last } from '../api';
import { cn } from '../lib/cn';
import { compact } from '../lib/format';
import {
    RANGES, ceiling, contentsOf, didLabel, groupBy, money, purposeLabel, rangeOf, slotLabel, slotStarts,
    slotsOf, totalOf, within,
} from '../lib/usage';
import { SM, useMediaQuery } from '../hooks/useMediaQuery';
import { Glass } from '../components/glass/Glass';
import { Button, Segmented } from '../components/ui/controls';
import { EmptyState, Skeleton } from '../components/ui/feedback';
import { locale, t } from '../i18n/index.js';

const REFRESH_MS = 60_000;

// stacked bottom to top, and always in this order: the cheap part first
const PARTS = [
    { key: 'cached', get label() { return t('usage.readFromCache'); }, color: 'color-mix(in oklab, var(--text-faint) 55%, transparent)' },
    { key: 'fresh', get label() { return t('usage.read'); }, color: 'var(--flux-act)' },
    { key: 'written', get label() { return t('usage.written'); }, color: 'var(--text)' },
];

const exact = (n) => n.toLocaleString(locale());

const kept = (range) => {
    const data = last(() => api.usage(rangeOf(range).hours));
    return data ? { range, ...data } : null;
};

export default function UsagePage() {
    const [rangeName, setRangeName] = useState('day');
    const [purpose, setPurpose] = useState(null);
    const [answer, setAnswer] = useState(() => kept('day'));
    const [error, setError] = useState('');

    const load = useCallback(async (name, signal) => {
        try {
            const data = await api.usage(rangeOf(name).hours, signal);
            setAnswer({ range: name, ...data });
            setError('');
        } catch (e) {
            if (e.name !== 'AbortError') setError(e.message);
        }
    }, []);

    useEffect(() => {
        const gone = new AbortController();
        setAnswer((was) => kept(rangeName) ?? was);
        load(rangeName, gone.signal);
        const timer = setInterval(() => load(rangeName, gone.signal), REFRESH_MS);
        return () => { gone.abort(); clearInterval(timer); };
    }, [rangeName, load]);

    // the last range stays on screen until the next one arrives
    const range = rangeOf(answer?.range || rangeName);
    const rows = useMemo(
        () => (answer ? within(answer.rows, range, answer.now) : []), [answer, range]);
    const purposes = useMemo(() => groupBy(rows, 'purpose'), [rows]);
    const shown = useMemo(
        () => (purpose ? rows.filter((row) => row.purpose === purpose) : rows), [rows, purpose]);
    const slots = useMemo(
        () => (answer ? slotsOf(shown, range, answer.now) : []), [shown, range, answer]);
    const models = useMemo(() => groupBy(shown, 'model'), [shown]);
    const contents = contentsOf(shown);
    const total = useMemo(() => totalOf(shown), [shown]);

    return (
        <div className="h-full overflow-y-auto pb-2 pr-0.5">
            <div className="mb-2.5 flex flex-wrap items-center gap-2.5">
                <Segmented value={rangeName} onChange={setRangeName} options={RANGES} />
                {purpose && (
                    <Button variant="outline" size="sm" onClick={() => setPurpose(null)}>
                        {t('usage.only', { purpose: purposeLabel(purpose) })} <X size={12} aria-label={t('usage.showEverything')} />
                    </Button>
                )}
                {error && answer && (
                    <span className="text-[12px] text-faint" role="status">
                        {t('usage.couldNotRefresh', { error })}
                    </span>
                )}
            </div>

            {!answer && !error && <Skeleton className="h-80" />}

            {!answer && error && (
                <Glass quiet className="rounded-b3">
                    <EmptyState
                        icon={Coins}
                        title={t('usage.couldNotReadWhatShe')}
                        action={<Button variant="outline" size="sm" onClick={() => load(rangeName)}>{t('common.tryAgain')}</Button>}
                    >
                        {error}
                    </EmptyState>
                </Glass>
            )}

            {answer && rows.length === 0 && (
                <Glass quiet className="rounded-b3">
                    <EmptyState icon={Coins} title={t('usage.nothingSpentInThisTime')}>
                        {t('usage.everyTimeSheThinksWhat')}
                    </EmptyState>
                </Glass>
            )}

            {answer && rows.length > 0 && (
                <div className="grid gap-2.5 xl:grid-cols-12">
                    <Glass quiet className="rounded-b3 p-4 xl:col-span-12">
                        <Headline total={total} purpose={purpose} />
                        <TokenChart slots={slots} range={range} />
                        <SlotTable slots={slots} range={range} />
                    </Glass>

                    <Glass quiet className="rounded-b3 p-4 xl:col-span-8">
                        <h2 className="font-display text-[13px] font-semibold text-text">{t('usage.whatItWentOn')}</h2>
                        <p className="mb-3 text-[12px] text-faint">{t('usage.pickOneToSeeOnly')}</p>
                        <Ranking
                            groups={purposes}
                            label={purposeLabel}
                            selected={purpose}
                            onSelect={(name) => setPurpose((was) => (was === name ? null : name))}
                        />
                    </Glass>

                    <div className="grid content-start gap-2.5 xl:col-span-4">
                        <Glass quiet className="rounded-b3 p-4">
                            <h2 className="font-display text-[13px] font-semibold text-text">{t('usage.whatSheReadsEachTime')}</h2>
                            <p className="mb-3 text-[12px] text-faint">{t('usage.howTheTokensSheReads')}</p>
                            <Ranking groups={contents} />
                        </Glass>
                        <Glass quiet className="rounded-b3 p-4">
                            <h2 className="mb-3 font-display text-[13px] font-semibold text-text">{t('usage.whichModel')}</h2>
                            <Ranking groups={models} label={(name) => name || t('usage.unknownModel')} />
                        </Glass>
                    </div>

                    <Glass quiet className="rounded-b3 p-4 xl:col-span-12">
                        <Jobs since={slotStarts(range, answer.now)[0]} purpose={purpose} asOf={answer.now} />
                    </Glass>
                </div>
            )}
        </div>
    );
}

function Headline({ total, purpose }) {
    const read = total.fresh + total.cached;
    const hit = read ? Math.round((total.cached / read) * 100) : 0;
    return (
        <div className="mb-5 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
            <div>
                <div className="flex flex-wrap items-end gap-x-6 gap-y-2">
                    <p className="font-display text-3xl font-bold leading-none text-text" title={exact(total.total)}>
                        {compact(total.total)}
                        <span className="ml-1.5 font-sans text-xs font-medium text-faint">{t('usage.tokens')}</span>
                    </p>
                    {total.priced > 0 && (
                        <p className="tnum font-display text-3xl font-bold leading-none text-text">
                            {money(total.cost)}
                            <span className="ml-1.5 font-sans text-xs font-medium text-faint">{t('usage.onOpenrouter')}</span>
                        </p>
                    )}
                </div>
                <p className="mt-2 text-[12px] text-dim">
                    {purpose ? `${purposeLabel(purpose)}: ` : ''}
                    {t(hit > 0 ? 'usage.callsAndCache' : 'usage.callsToTheModel', { count: total.calls, calls: exact(total.calls), hit })}
                </p>
                {total.priced > 0 && total.priced < total.calls && (
                    <p className="mt-1 text-[12px] text-faint">
                        {t('usage.thePriceIsKnownFor', { count: total.priced, priced: exact(total.priced) })}
                    </p>
                )}
            </div>
            <ul className="flex flex-wrap gap-x-4 gap-y-1">
                {PARTS.map((part) => (
                    <li key={part.key} className="flex items-center gap-1.5 text-[12px] text-dim">
                        <span className="h-2 w-2 rounded-[2px]" style={{ background: part.color }} />
                        {part.label}
                        <span className="tnum font-mono text-faint">{compact(total[part.key])}</span>
                    </li>
                ))}
            </ul>
        </div>
    );
}

function TokenChart({ slots, range }) {
    const [over, setOver] = useState(null);
    const top = ceiling(Math.max(...slots.map((slot) => slot.total)));
    // a handful of names whatever the number of bars, fewer on a phone, always the last
    const wide = useMediaQuery(SM);
    const every = Math.ceil(slots.length / (wide ? 6 : 3));
    const named = (i) => (slots.length - 1 - i) % every === 0;
    const focus = over === null ? null : slots[over];

    return (
        <div className="flex gap-2" onPointerLeave={() => setOver(null)}>
            <div className="tnum flex h-52 w-9 shrink-0 flex-col justify-between text-right font-mono text-[11px] leading-none text-faint">
                <span>{compact(top)}</span>
                <span>{compact(top / 2)}</span>
                <span>0</span>
            </div>
            <div className="min-w-0 flex-1">
                <div className="relative h-52">
                    {['0%', '50%', '100%'].map((y) => (
                        <span key={y} className="absolute inset-x-0 h-px bg-line" style={{ top: y }} aria-hidden="true" />
                    ))}
                    <div className="absolute inset-0 flex">
                        {slots.map((slot, i) => (
                            <button
                                key={slot.start}
                                type="button"
                                aria-label={[
                                    `${slotLabel(slot.start, range, true)}: ${t('usage.tokens2', { total: exact(slot.total) })}`,
                                    t('usage.callCount', { count: slot.calls, calls: exact(slot.calls) }),
                                    slot.priced > 0 ? money(slot.cost) : '',
                                ].filter(Boolean).join(', ')}
                                onPointerEnter={() => setOver(i)}
                                onFocus={() => setOver(i)}
                                onBlur={() => setOver(null)}
                                className={cn(
                                    'flex h-full min-w-0 flex-1 cursor-default items-end justify-center rounded-sm px-px transition-colors',
                                    over === i && 'bg-fill-2',
                                )}
                            >
                                <Bar slot={slot} top={top} />
                            </button>
                        ))}
                    </div>
                    {focus && <Tooltip slot={focus} range={range} at={(over + 0.5) / slots.length} />}
                </div>
                <div className="mt-1.5 flex">
                    {slots.map((slot, i) => (
                        <span key={slot.start} className="relative h-3 min-w-0 flex-1">
                            {named(i) && (
                                <span className={cn(
                                    'absolute top-0 whitespace-nowrap font-mono text-[11px] leading-none text-faint',
                                    i === slots.length - 1 ? 'right-0' : 'left-1/2 -translate-x-1/2',
                                )}>
                                    {slotLabel(slot.start, range)}
                                </span>
                            )}
                        </span>
                    ))}
                </div>
            </div>
        </div>
    );
}

function Bar({ slot, top }) {
    if (!slot.total) return null;
    return (
        <span
            className="flex w-full max-w-6 flex-col-reverse overflow-hidden rounded-t-[4px]"
            style={{ height: `${(slot.total / top) * 100}%`, minHeight: 2 }}
        >
            {PARTS.map((part) => slot[part.key] > 0 && (
                <span key={part.key} className="w-full" style={{ flexGrow: slot[part.key], flexBasis: 0, background: part.color }} />
            ))}
        </span>
    );
}

function Tooltip({ slot, range, at }) {
    return (
        <div
            role="tooltip"
            className="pointer-events-none absolute top-0 z-10 w-44 rounded-b2 border border-line-strong bg-raised p-2.5"
            // leaning as it goes, so the first bar's and the last bar's both stay inside
            style={{ left: `${at * 100}%`, transform: `translateX(-${at * 100}%)` }}
        >
            <p className="text-[12px] text-dim">{slotLabel(slot.start, range, true)}</p>
            <p className="tnum font-display text-sm font-semibold text-text">{t('usage.tokens2', { total: exact(slot.total) })}</p>
            <dl className="mt-1.5 space-y-0.5">
                {[...PARTS].reverse().map((part) => (
                    <div key={part.key} className="flex items-center gap-1.5 text-[12px]">
                        <span className="h-2 w-2 shrink-0 rounded-[2px]" style={{ background: part.color }} />
                        <dt className="text-dim">{part.label}</dt>
                        <dd className="tnum ml-auto font-mono text-text">{exact(slot[part.key])}</dd>
                    </div>
                ))}
                <div className="flex text-[12px]">
                    <dt className="text-dim">{t('usage.calls2')}</dt>
                    <dd className="tnum ml-auto font-mono text-text">{exact(slot.calls)}</dd>
                </div>
                {slot.priced > 0 && (
                    <div className="flex text-[12px]">
                        <dt className="text-dim">{t('common.cost')}</dt>
                        <dd className="tnum ml-auto font-mono text-text">{money(slot.cost)}</dd>
                    </div>
                )}
            </dl>
        </div>
    );
}

const ORDERS = [
    { value: 'cost', get label() { return t('usage.mostExpensive'); } },
    { value: 'latest', get label() { return t('usage.latest'); } },
];

// `asOf` only says when to ask again: it moves each time the page refreshes
function Jobs({ since, purpose, asOf }) {
    const [order, setOrder] = useState('cost');
    const [jobs, setJobs] = useState(() => last(() => api.usageJobs({ since, purpose, order: 'cost' }))?.jobs ?? null);
    const [error, setError] = useState('');

    useEffect(() => {
        const gone = new AbortController();
        api.usageJobs({ since, purpose, order }, gone.signal)
            .then((data) => { setJobs(data.jobs); setError(''); })
            .catch((e) => { if (e.name !== 'AbortError') setError(e.message); });
        return () => gone.abort();
    }, [since, purpose, order, asOf]);

    return (
        <>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2.5">
                <div>
                    <h2 className="font-display text-[13px] font-semibold text-text">{t('usage.oneByOne')}</h2>
                    <p className="text-[12px] text-faint">{t('usage.openOneToSeeWhat')}</p>
                </div>
                <Segmented size="sm" value={order} onChange={setOrder} options={ORDERS} />
            </div>
            {error && <p className="text-[12px] text-faint" role="status">{t('usage.couldNotReadTheList', { error })}</p>}
            {!jobs && !error && <Skeleton className="h-40" />}
            {jobs?.length === 0 && <p className="text-[13px] text-dim">{t('usage.nothingToListInThis')}</p>}
            <ul className="divide-y divide-line">
                {jobs?.map((job) => <li key={job.id}><JobRow job={job} /></li>)}
            </ul>
        </>
    );
}

function JobRow({ job }) {
    const when = new Date(job.at * 1000).toLocaleString(locale(), {
        day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
    });
    const did = didLabel(job.did);
    const total = job.prompt_tokens + job.completion_tokens;
    const split = [
        ...contentsOf([job]).map((part) => ({ ...part, name: t('usage.read2', { value: part.name.toLowerCase() }) })),
        { name: t('usage.written'), total: job.completion_tokens },
    ];
    return (
        <details className="group">
            <summary className="flex cursor-pointer list-none items-center gap-3 rounded-b1 px-2 py-2 transition-colors hover:bg-fill-2 [&::-webkit-details-marker]:hidden">
                <ChevronRight size={13} className="shrink-0 text-faint transition-transform group-open:rotate-90" aria-hidden="true" />
                <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13px] text-text">{job.about || purposeLabel(job.purpose)}</span>
                    <span className="block truncate text-[12px] text-faint">
                        {job.about ? `${purposeLabel(job.purpose)}, ${when}` : when}
                    </span>
                </span>
                {job.priced_calls > 0 && (
                    <span className="tnum shrink-0 font-mono text-[12px] text-text">{money(job.cost)}</span>
                )}
                <span className="tnum shrink-0 font-mono text-[12px] text-dim" title={t('usage.tokens2', { total: exact(total) })}>
                    {compact(total)}
                </span>
            </summary>
            <div className="pb-3 pl-9 pr-2">
                {job.about && <p className="mb-2 break-words text-[12px] text-dim">{job.about}</p>}
                <dl className="max-w-lg space-y-0.5 text-[12px]">
                    {split.map((part) => (
                        <div key={part.name} className="flex gap-3">
                            <dt className="text-dim">{part.name}</dt>
                            <dd className="tnum ml-auto font-mono text-text">{exact(part.total)}</dd>
                        </div>
                    ))}
                </dl>
                <p className="mt-2 text-[12px] text-faint">
                    {t(job.cached_tokens > 0 ? 'usage.jobCallsAndCache' : 'usage.jobCalls', {
                        count: job.calls, calls: exact(job.calls), cached: exact(job.cached_tokens),
                        model: job.model || t('usage.anUnknownModel'),
                    })}
                    {did && ` ${t('usage.whatSheDid', { did })}`}
                </p>
            </div>
        </details>
    );
}

function Ranking({ groups, label = (name) => name, selected, onSelect }) {
    const most = Math.max(1, ...groups.map((group) => group.total));
    const all = groups.reduce((sum, group) => sum + group.total, 0);
    return (
        <ul className="space-y-1">
            {groups.map((group) => {
                const body = (
                    <>
                        <span className="flex items-baseline gap-3">
                            <span className="min-w-0 truncate text-[13px] text-text">{label(group.name)}</span>
                            <span className="tnum ml-auto shrink-0 font-mono text-[12px] text-dim" title={exact(group.total)}>
                                {compact(group.total)}
                            </span>
                            {group.priced > 0 && (
                                <span className="tnum shrink-0 font-mono text-[12px] text-text">{money(group.cost)}</span>
                            )}
                            <span className="tnum w-9 shrink-0 text-right font-mono text-[12px] text-faint">
                                {all ? Math.round((group.total / all) * 100) : 0}%
                            </span>
                        </span>
                        <span className="mt-1.5 block h-1.5 w-full rounded-full bg-fill-2">
                            <span
                                className="block h-full rounded-full"
                                style={{ width: `${(group.total / most) * 100}%`, background: 'var(--flux-act)' }}
                            />
                        </span>
                    </>
                );
                const dimmed = selected && selected !== group.name;
                return (
                    <li key={group.name} className={cn('transition-opacity', dimmed && 'opacity-45')}>
                        {onSelect ? (
                            <button
                                type="button"
                                aria-pressed={selected === group.name}
                                onClick={() => onSelect(group.name)}
                                className="block w-full rounded-b1 px-2 py-1.5 text-left transition-colors hover:bg-fill-2"
                            >
                                {body}
                            </button>
                        ) : <div className="px-2 py-1.5">{body}</div>}
                    </li>
                );
            })}
        </ul>
    );
}

function SlotTable({ slots, range }) {
    const priced = slots.some((slot) => slot.priced > 0);
    return (
        <details className="mt-4">
            <summary className="cursor-pointer text-[12px] text-faint hover:text-dim">{t('usage.showTheNumbers')}</summary>
            <div className="mt-2 max-h-64 overflow-auto">
                <table className="tnum w-full text-right font-mono text-[12px] text-dim">
                    <thead className="text-faint">
                        <tr>
                            <th scope="col" className="py-1 text-left font-normal">{t('usage.when')}</th>
                            {PARTS.map((part) => (
                                <th key={part.key} scope="col" className="py-1 pl-3 font-normal">{part.label}</th>
                            ))}
                            <th scope="col" className="py-1 pl-3 font-normal">{t('usage.calls2')}</th>
                            {priced && <th scope="col" className="py-1 pl-3 font-normal">{t('common.cost')}</th>}
                        </tr>
                    </thead>
                    <tbody>
                        {slots.map((slot) => (
                            <tr key={slot.start} className="border-t border-line">
                                <th scope="row" className="py-1 text-left font-normal">{slotLabel(slot.start, range, true)}</th>
                                {PARTS.map((part) => <td key={part.key} className="py-1 pl-3">{exact(slot[part.key])}</td>)}
                                <td className="py-1 pl-3">{exact(slot.calls)}</td>
                                {priced && <td className="py-1 pl-3">{slot.priced > 0 ? money(slot.cost) : ''}</td>}
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
        </details>
    );
}
