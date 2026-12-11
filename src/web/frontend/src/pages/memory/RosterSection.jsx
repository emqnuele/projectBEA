import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowDown, ArrowUp, Eye, EyeOff, IdCard, Search, Trash2, Users } from 'lucide-react';
import { api } from '../../api';
import { compact, relativeTime } from '../../lib/format';
import { cn } from '../../lib/cn';
import { filterRoster, platformLabel, sortRoster } from '../../lib/memory';
import { useDialog } from '../../state/DialogProvider';
import { useToast } from '../../state/ToastProvider';
import { Glass } from '../../components/glass/Glass';
import { IconButton } from '../../components/ui/controls';
import { Badge, EmptyState } from '../../components/ui/feedback';
import { Chips, SearchBox, SectionSkeleton } from './parts';

const COLUMNS = [
    { key: 'name', label: 'Name' },
    { key: 'platform', label: 'Where' },
    { key: 'message_count', label: 'Messages', right: true },
    { key: 'session_count', label: 'Sessions', right: true },
    { key: 'last_seen', label: 'Last seen', right: true },
];

export default function RosterSection({ onChanged }) {
    const [roster, setRoster] = useState(null);
    const [query, setQuery] = useState('');
    const [platform, setPlatform] = useState('all');
    const [only, setOnly] = useState('all');
    const [sort, setSort] = useState({ key: 'last_seen', direction: 'desc' });
    const toast = useToast();
    const dialog = useDialog();

    const load = useCallback(() => api.roster(500).then(setRoster).catch((e) => {
        setRoster([]);
        toast.error('Could not read the roster', e.message);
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
            toast.error('Could not change it', e.message);
        }
    };

    const forget = async (entry) => {
        const ok = await dialog.confirm({
            title: `Forget ${entry.name || entry.identity}?`,
            message: 'Their tally and every memory written about them or attributed to them goes. '
                + 'A card they have keeps its facts but loses this account. This cannot be undone.',
            confirmLabel: 'Forget them',
            danger: true,
        });
        if (!ok) return;
        try {
            const result = await api.forgetAccount(entry.identity);
            toast.success(`Forgot ${entry.name || entry.identity}`, result.memories ? `${result.memories} memories removed` : undefined);
            setRoster((all) => all.filter((e) => e.identity !== entry.identity));
            onChanged?.();
        } catch (e) {
            toast.error('Could not forget them', e.message);
        }
    };

    const sortBy = (key) => setSort((s) => ({
        key, direction: s.key === key ? (s.direction === 'asc' ? 'desc' : 'asc') : (key === 'name' || key === 'platform' ? 'asc' : 'desc'),
    }));

    if (roster === null) return <SectionSkeleton />;

    if (roster.length === 0) {
        return (
            <EmptyState icon={Users} title="Nobody on the roster yet">
                Everyone who says something on any channel gets a tally here, long before she decides
                they are worth a card.
            </EmptyState>
        );
    }

    return (
        <Glass quiet className="overflow-hidden rounded-b3">
            <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2.5">
                <SearchBox value={query} onChange={setQuery} icon={Search} placeholder="Find someone" className="w-full sm:w-64" />
                <Chips
                    value={platform}
                    onChange={setPlatform}
                    options={[
                        { value: 'all', label: 'All', count: roster.length },
                        ...Object.entries(platforms).map(([p, n]) => ({ value: p, label: platformLabel(p), count: n })),
                    ]}
                />
                <Chips
                    value={only}
                    onChange={setOnly}
                    className="ml-auto"
                    options={[
                        { value: 'all', label: 'Anyone' },
                        { value: 'card', label: 'Has a card' },
                        { value: 'stranger', label: 'No card' },
                        { value: 'noticed', label: 'Noticed' },
                    ]}
                />
            </div>

            <div className="overflow-x-auto">
                <table className="w-full min-w-[42rem] text-left">
                    <thead>
                        <tr className="border-b border-line font-mono text-[9px] uppercase tracking-wider text-faint">
                            {COLUMNS.map((c) => (
                                <th key={c.key} className={cn('px-3 py-2 font-semibold', c.right && 'text-right')}>
                                    <button
                                        type="button"
                                        onClick={() => sortBy(c.key)}
                                        className={cn('inline-flex items-center gap-1 uppercase hover:text-text', sort.key === c.key && 'text-text')}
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
                                        {entry.person_id && <Badge color="var(--cognition)">card</Badge>}
                                        {entry.marked && <Badge color="var(--vital)">noticed</Badge>}
                                    </span>
                                    <span className="block truncate font-mono text-[10px] text-faint">{entry.identity}</span>
                                </td>
                                <td className="px-3 py-2 text-[11.5px] text-dim">{platformLabel(entry.platform)}</td>
                                <td className="tnum px-3 py-2 text-right font-mono text-[11px] text-dim">{compact(entry.message_count)}</td>
                                <td className="tnum px-3 py-2 text-right font-mono text-[11px] text-dim">{entry.session_count}</td>
                                <td className="px-3 py-2 text-right font-mono text-[11px] text-faint">{relativeTime(entry.last_seen)}</td>
                                <td className="px-2 py-1.5">
                                    <span className="flex justify-end gap-0.5">
                                        {entry.person_id && (
                                            <Link
                                                to={`/dashboard/memory/people/${encodeURIComponent(entry.person_id)}`}
                                                title="Open their card"
                                                aria-label="Open their card"
                                                className="inline-grid h-7 w-7 place-items-center rounded-b1 text-dim hover:bg-fill-2 hover:text-text"
                                            >
                                                <IdCard size={13} />
                                            </Link>
                                        )}
                                        <IconButton size="sm" label={entry.marked ? 'Stop noticing' : 'Mark as noticed'} onClick={() => toggleNoticed(entry)}>
                                            {entry.marked ? <EyeOff size={13} /> : <Eye size={13} />}
                                        </IconButton>
                                        <IconButton size="sm" label="Forget them" onClick={() => forget(entry)} className="hover:text-[color:var(--flux-err)]">
                                            <Trash2 size={13} />
                                        </IconButton>
                                    </span>
                                </td>
                            </tr>
                        ))}
                    </tbody>
                </table>
                {rows.length === 0 && <p className="py-10 text-center text-[12px] text-faint">Nobody matches these filters.</p>}
            </div>
        </Glass>
    );
}
