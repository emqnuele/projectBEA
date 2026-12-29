import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowDown, ArrowUp, Eye, EyeOff, IdCard, Search, Trash2, Users } from 'lucide-react';
import { api, last } from '../../api';
import { compact, relativeTime } from '../../lib/format';
import { cn } from '../../lib/cn';
import { filterRoster, platformLabel, sortRoster } from '../../lib/memory';
import { useDialog } from '../../state/DialogProvider';
import { useToast } from '../../state/ToastProvider';
import { Glass } from '../../components/glass/Glass';
import { IconButton } from '../../components/ui/controls';
import { Badge, EmptyState } from '../../components/ui/feedback';
import { Chips, SearchBox, SectionSkeleton } from './parts';
import { t } from '../../i18n/index.js';

const COLUMNS = [
    { key: 'name', get label() { return t('common.name'); } },
    { key: 'platform', get label() { return t('memoryRoster.where'); } },
    { key: 'message_count', get label() { return t('memoryRoster.messages'); }, right: true },
    { key: 'session_count', get label() { return t('memoryRoster.sessions'); }, right: true },
    { key: 'last_seen', get label() { return t('memoryRoster.lastSeen'); }, right: true },
];

export default function RosterSection({ onChanged }) {
    const [roster, setRoster] = useState(() => last(() => api.roster(500)) ?? null);
    const [query, setQuery] = useState('');
    const [platform, setPlatform] = useState('all');
    const [only, setOnly] = useState('all');
    const [sort, setSort] = useState({ key: 'last_seen', direction: 'desc' });
    const toast = useToast();
    const dialog = useDialog();

    const load = useCallback(() => api.roster(500).then(setRoster).catch((e) => {
        setRoster((was) => was ?? []);
        toast.error(t('memoryRoster.couldNotReadTheRoster'), e.message);
    }), [toast]);

    useEffect(() => { load(); }, [load]);

    const platforms = useMemo(() => {
        const counts = {};
        for (const e of roster || []) counts[e.platform] = (counts[e.platform] || 0) + 1;
        return counts;
    }, [roster]);

    const rows = useMemo(
        () => sortRoster(filterRoster(roster || [], { query, platform, only }), sort.key, sort.direction),
        [roster, query, platform, only, sort],
    );

    const toggleNoticed = async (entry) => {
        try {
            await api.setNoticed(entry.identity, !entry.marked);
            setRoster((all) => all.map((e) => (e.identity === entry.identity ? { ...e, marked: !e.marked } : e)));
        } catch (e) {
            toast.error(t('memoryRoster.couldNotChangeIt'), e.message);
        }
    };

    const forget = async (entry) => {
        const ok = await dialog.confirm({
            title: t('memoryRoster.forget', { value: entry.name || entry.identity }),
            message: t('memoryRoster.theirTallyAndEveryMemory'),
            confirmLabel: t('memoryRoster.forgetThem'),
            danger: true,
        });
        if (!ok) return;
        try {
            const result = await api.forgetAccount(entry.identity);
            toast.success(t('memoryRoster.forgot', { value: entry.name || entry.identity }), result.memories ? t('memoryRoster.memoriesRemoved', { count: result.memories }) : undefined);
            setRoster((all) => all.filter((e) => e.identity !== entry.identity));
            onChanged?.();
        } catch (e) {
            toast.error(t('memoryRoster.couldNotForgetThem'), e.message);
        }
    };

    const sortBy = (key) => setSort((s) => ({
        key, direction: s.key === key ? (s.direction === 'asc' ? 'desc' : 'asc') : (key === 'name' || key === 'platform' ? 'asc' : 'desc'),
    }));

    if (roster === null) return <SectionSkeleton />;

    if (roster.length === 0) {
        return (
            <EmptyState icon={Users} title={t('memoryRoster.nobodyOnTheRosterYet')}>
                {t('memoryRoster.everyoneWhoSaysSomethingOn')}
            </EmptyState>
        );
    }

    return (
        <Glass quiet className="overflow-hidden rounded-b3">
            <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2.5">
                <SearchBox value={query} onChange={setQuery} icon={Search} placeholder={t('memoryRoster.findSomeone')} className="w-full sm:w-64" />
                <Chips
                    value={platform}
                    onChange={setPlatform}
                    options={[
                        { value: 'all', label: t('memoryRoster.all'), count: roster.length },
                        ...Object.entries(platforms).map(([p, n]) => ({ value: p, label: platformLabel(p), count: n })),
                    ]}
                />
                <Chips
                    value={only}
                    onChange={setOnly}
                    className="ml-auto"
                    options={[
                        { value: 'all', label: t('memoryRoster.anyone') },
                        { value: 'card', label: t('memoryRoster.hasACard') },
                        { value: 'stranger', label: t('memoryRoster.noCard') },
                        { value: 'noticed', label: t('memoryRoster.noticed') },
                    ]}
                />
            </div>

            <div className="overflow-x-auto">
                <table className="w-full min-w-[42rem] text-left">
                    <thead>
                        <tr className="border-b border-line eyebrow text-faint">
                            {COLUMNS.map((c) => (
                                <th key={c.key} className={cn('px-3 py-2 font-semibold', c.right && 'text-right')}>
                                    <button
                                        type="button"
                                        onClick={() => sortBy(c.key)}
                                        className={cn('inline-flex items-center gap-1 hover:text-text', sort.key === c.key && 'text-text')}
                                    >
                                        {c.label}
                                        {sort.key === c.key && (sort.direction === 'asc' ? <ArrowUp size={10} /> : <ArrowDown size={10} />)}
                                    </button>
                                </th>
                            ))}
                            <th className="w-24 px-3 py-2" />
                        </tr>
                    </thead>
                    <tbody>
                        {rows.map((entry) => (
                            <tr key={entry.identity} className="group border-b border-line last:border-0 hover:bg-fill">
                                <td className="px-3 py-2">
                                    <span className="flex min-w-0 items-center gap-2">
                                        <span className="truncate text-[12.5px] text-text">{entry.name || entry.identity}</span>
                                        {entry.person_id && <Badge color="var(--cognition)">{t('memoryRoster.card')}</Badge>}
                                        {entry.marked && <Badge color="var(--vital)">{t('memoryRoster.noticed2')}</Badge>}
                                    </span>
                                    <span className="block truncate font-mono text-[11px] text-faint">{entry.identity}</span>
                                </td>
                                <td className="px-3 py-2 text-[12px] text-dim">{platformLabel(entry.platform)}</td>
                                <td className="tnum px-3 py-2 text-right font-mono text-[12px] text-dim">{compact(entry.message_count)}</td>
                                <td className="tnum px-3 py-2 text-right font-mono text-[12px] text-dim">{entry.session_count}</td>
                                <td className="px-3 py-2 text-right font-mono text-[12px] text-faint">{relativeTime(entry.last_seen)}</td>
                                <td className="px-2 py-1.5">
                                    <span className="flex justify-end gap-0.5">
                                        {entry.person_id && (
                                            <Link
                                                to={`/dashboard/memory/people/${encodeURIComponent(entry.person_id)}`}
                                                title={t('memoryRoster.openTheirCard')}
                                                aria-label={t('memoryRoster.openTheirCard')}
                                                className="inline-grid h-7 w-7 place-items-center rounded-b1 text-dim hover:bg-fill-2 hover:text-text"
                                            >
                                                <IdCard size={13} />
                                            </Link>
                                        )}
                                        <IconButton size="sm" label={entry.marked ? t('memoryRoster.stopNoticing') : t('memoryRoster.markAsNoticed')} onClick={() => toggleNoticed(entry)}>
                                            {entry.marked ? <EyeOff size={13} /> : <Eye size={13} />}
                                        </IconButton>
                                        <IconButton size="sm" label={t('memoryRoster.forgetThem')} onClick={() => forget(entry)} className="hover:text-[color:var(--flux-err)]">
                                            <Trash2 size={13} />
                                        </IconButton>
                                    </span>
                                </td>
                            </tr>
                        ))}
                    </tbody>
                </table>
                {rows.length === 0 && <p className="py-10 text-center text-[12px] text-faint">{t('memoryRoster.nobodyMatchesTheseFilters')}</p>}
            </div>
        </Glass>
    );
}
