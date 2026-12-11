import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Brain, History, RefreshCw } from 'lucide-react';
import { api } from '../../api';
import { compact, timeOfDay } from '../../lib/format';
import { cn } from '../../lib/cn';
import { useToast } from '../../state/ToastProvider';
import { Glass } from '../../components/glass/Glass';
import { Switch } from '../../components/ui/controls';
import { Badge, EmptyState } from '../../components/ui/feedback';
import { Chips, Panel, SectionSkeleton } from './parts';

const ROLE = {
    user: { label: 'heard', color: 'var(--flux-in)' },
    assistant: { label: 'she said', color: 'var(--vital)' },
    tool: { label: 'did', color: 'var(--flux-tool)' },
    system: { label: 'note', color: 'var(--text-faint)' },
};

/**
 * Her working memory: the one context window every turn is built from, as it
 * is right now, and the prose the last one handed over to this one. Read only:
 * this is what she is thinking with, not what she wrote down.
 */
export default function MindSection() {
    const [data, setData] = useState(null);
    const [live, setLive] = useState(true);
    const [room, setRoom] = useState('all');
    const toast = useToast();

    const load = useCallback(() => api.memoryWindow().then(setData).catch((e) => {
        setData({ enabled: false, rows: [], status: {}, continuity: '' });
        toast.error('Could not read her working memory', e.message);
    }), [toast]);

    useEffect(() => { load(); }, [load]);
    useEffect(() => {
        if (!live) return undefined;
        const t = setInterval(load, 4000);
        return () => clearInterval(t);
    }, [live, load]);

    const rooms = useMemo(() => {
        const counts = {};
        for (const r of data?.rows || []) counts[r.key] = (counts[r.key] || 0) + 1;
        return counts;
    }, [data]);

    if (data === null) return <SectionSkeleton />;

    const status = data.status || {};
    const used = status.total_tokens || data.rows.reduce((n, r) => n + (r.tokens || 0), 0);
    const max = status.max_tokens || 0;
    const trigger = status.trigger_tokens || 0;
    const rows = data.rows.filter((r) => room === 'all' || r.key === room).slice().reverse();

    return (
        <div className="mx-auto w-full max-w-5xl space-y-2.5">
            <Glass quiet className="rounded-b3 p-4">
                <div className="flex flex-wrap items-center gap-3">
                    <Brain size={15} style={{ color: 'var(--vital)' }} />
                    <div className="mr-auto">
                        <p className="font-display text-[13px] font-semibold text-text">What is in her head right now</p>
                        <p className="text-[11px] text-faint">
                            {data.rows.length} lines · {compact(used)} tokens
                            {max ? ` of ${compact(max)}` : ''}
                            {status.handoff_running ? ' · handing over to a fresh window' : ''}
                        </p>
                    </div>
                    <label className="flex items-center gap-2 text-[11px] text-dim">
                        <RefreshCw size={11} className={cn(live && 'animate-spin [animation-duration:3s]')} /> Live
                        <Switch checked={live} onChange={setLive} label="Refresh on its own" />
                    </label>
                </div>
                {max > 0 && (
                    <div className="relative mt-3 h-2 overflow-hidden rounded-full bg-fill-3" title="How full the window is; at the mark she hands over to a fresh one">
                        <span className="absolute inset-y-0 left-0 rounded-full" style={{ width: `${Math.min(100, (used / max) * 100)}%`, background: 'var(--vital)' }} />
                        {trigger > 0 && <span className="absolute inset-y-0 w-0.5 bg-[color:var(--text)]" style={{ left: `${(trigger / max) * 100}%` }} />}
                    </div>
                )}
            </Glass>

            {data.continuity && (
                <Panel icon={History} title="Carried over from before" hint="When the window fills she sums it up and starts a fresh one with this.">
                    <p className="whitespace-pre-wrap text-[12.5px] leading-relaxed text-dim">{data.continuity}</p>
                </Panel>
            )}

            {Object.keys(rooms).length > 1 && (
                <Chips
                    value={room}
                    onChange={setRoom}
                    options={[{ value: 'all', label: 'Every room', count: data.rows.length },
                        ...Object.entries(rooms).map(([key, n]) => ({ value: key, label: key, count: n }))]}
                />
            )}

            {rows.length === 0 ? (
                <EmptyState icon={Brain} title="Her head is empty">
                    {data.enabled ? 'Nothing has happened since she last slept.' : 'The mind is not running.'}
                </EmptyState>
            ) : (
                <Glass quiet className="divide-y divide-[color:var(--line)] rounded-b3">
                    {rows.map((row) => {
                        const role = ROLE[row.role] || ROLE.system;
                        return (
                            <div key={row.seq} className="flex gap-3 px-4 py-2.5">
                                <span className="w-12 shrink-0 pt-0.5 font-mono text-[10px] text-faint">{timeOfDay(row.ts)}</span>
                                <div className="min-w-0 flex-1">
                                    <p className="mb-1 flex flex-wrap items-center gap-1.5 font-mono text-[10px] text-faint">
                                        <Badge color={role.color}>{row.tool ? `did ${row.tool}` : role.label}</Badge>
                                        {row.author && <span className="text-dim">{row.author}</span>}
                                        {row.addressee && <span>→ {row.addressee}</span>}
                                        <span>{row.key}</span>
                                        {row.mood && <span>· {row.mood}</span>}
                                        <span className="ml-auto">{row.tokens} tok</span>
                                    </p>
                                    <p className="whitespace-pre-wrap break-words text-[12.5px] leading-snug text-text">{row.content}</p>
                                </div>
                            </div>
                        );
                    })}
                </Glass>
            )}
        </div>
    );
}
