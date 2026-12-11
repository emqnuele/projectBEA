import React, { useState } from 'react';
import { Search } from 'lucide-react';
import { api } from '../../api';
import { SCOPES } from '../../lib/memory';
import { useToast } from '../../state/ToastProvider';
import { Glass } from '../../components/glass/Glass';
import { Button } from '../../components/ui/controls';
import { Spinner } from '../../components/ui/feedback';
import { Chips } from './parts';
import { MemoryRow } from './NotebookSection';

const EXAMPLES = ['what does she know about minecraft?', 'who plays with her most?', 'what happened last night?'];

export default function RecallSection({ onChanged }) {
    const [query, setQuery] = useState('');
    const [result, setResult] = useState(null);
    const [busy, setBusy] = useState(false);
    const [scope, setScope] = useState('all');
    const toast = useToast();

    const search = async (text) => {
        const q = (text ?? query).trim();
        if (!q) return;
        setQuery(q);
        setBusy(true);
        try {
            setResult(await api.recall(q, 12));
        } catch (e) {
            toast.error('Recall failed', e.message);
        } finally {
            setBusy(false);
        }
    };

    const drop = (id) => setResult((r) => ({
        facts: r.facts.filter((m) => m.id !== id),
        hers: r.hers.filter((m) => m.id !== id),
    }));

    const inScope = (item) => scope === 'all' || (item.scope || 'diary') === scope;

    return (
        <div className="mx-auto w-full max-w-5xl space-y-2.5">
            <Glass className="rounded-b3 p-5">
                <h2 className="font-display text-lg font-bold text-text">Ask her memory something</h2>
                <p className="mt-1 max-w-2xl text-[12px] leading-relaxed text-dim">
                    The same search she runs on herself every turn, by meaning rather than by words. What people
                    told her is kept apart from what she said herself: she invents on purpose, and her own lines
                    must never come back as truth. A wrong result can be corrected or deleted right here.
                </p>
                <form onSubmit={(e) => { e.preventDefault(); search(); }} className="mt-4 flex gap-2">
                    <input
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                        placeholder="what does she know about minecraft?"
                        aria-label="Search her memory"
                        className="min-w-0 flex-1 rounded-b2 border border-line bg-fill px-3 py-2 text-[13px] text-text outline-none transition-colors placeholder:text-faint focus:border-line-strong"
                    />
                    <Button type="submit" variant="primary" loading={busy} disabled={!query.trim()}>
                        <Search size={14} /> Recall
                    </Button>
                </form>
                {!result && (
                    <div className="mt-3 flex flex-wrap gap-1.5">
                        {EXAMPLES.map((e) => (
                            <button key={e} type="button" onClick={() => search(e)} className="rounded-full border border-line px-2.5 py-1 text-[11px] text-dim hover:border-line-strong hover:text-text">
                                {e}
                            </button>
                        ))}
                    </div>
                )}
            </Glass>

            {busy && <div className="flex justify-center py-8"><Spinner size={20} /></div>}

            {result && !busy && (
                <>
                    <Chips
                        value={scope}
                        onChange={setScope}
                        className="justify-center"
                        options={[
                            { value: 'all', label: 'Everything' },
                            ...Object.entries(SCOPES).map(([value, s]) => ({ value, label: s.label })),
                        ]}
                    />
                    <div className="grid gap-2.5 md:grid-cols-2">
                        {[
                            { title: 'What people told her', tone: 'var(--flux-in)', items: result.facts, empty: 'Nothing close enough in what others have said.' },
                            { title: 'Things she said herself', tone: 'var(--vital)', items: result.hers, empty: 'She has not said anything close to this.' },
                        ].map((column) => {
                            const items = column.items.filter(inScope);
                            return (
                                <Glass quiet key={column.title} className="rounded-b3 p-2">
                                    <h3 className="px-2 pb-1.5 pt-1.5 font-display text-[12px] font-semibold" style={{ color: column.tone }}>
                                        {column.title} <span className="font-mono text-[10px] text-faint">{items.length}</span>
                                    </h3>
                                    {items.length === 0 ? (
                                        <p className="py-6 text-center text-[12px] text-faint">{column.empty}</p>
                                    ) : (
                                        <div className="space-y-0.5">
                                            {items.map((item, i) => (
                                                <MemoryRow
                                                    key={item.id ?? i}
                                                    item={item}
                                                    onSave={item.id ? async (text) => {
                                                        await api.editEntry(item.id, text);
                                                        toast.success('Rewritten');
                                                        search();
                                                    } : undefined}
                                                    onDelete={item.id ? async () => {
                                                        await api.deleteEntry(item.id);
                                                        drop(item.id);
                                                        onChanged?.();
                                                    } : undefined}
                                                />
                                            ))}
                                        </div>
                                    )}
                                </Glass>
                            );
                        })}
                    </div>
                </>
            )}
        </div>
    );
}
