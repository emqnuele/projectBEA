import React, { useCallback, useEffect, useRef, useState } from 'react';
import { BookOpen, NotebookPen, Search } from 'lucide-react';
import { api } from '../../api';
import { dayAndTime } from '../../lib/format';
import { byDay, SCOPES, scopeLabel, WRITABLE_SCOPES } from '../../lib/memory';
import { useToast } from '../../state/ToastProvider';
import { Glass } from '../../components/glass/Glass';
import { Button } from '../../components/ui/controls';
import { Badge, EmptyState, Spinner } from '../../components/ui/feedback';
import { Select, TextArea, TextInput } from '../../components/ui/fields';
import { Chips, EditableRow, SearchBox, SectionSkeleton } from './parts';

const PAGE = 30;

/**
 * The notebook: every long-term memory, newest first, one row each.
 *
 * Recall finds what is close in meaning; this is the whole notebook, so a
 * wrong line can be found by its words and taken out or rewritten.
 */
export default function NotebookSection({ onChanged }) {
    const [scope, setScope] = useState('');
    const [source, setSource] = useState('');
    const [query, setQuery] = useState('');
    const [debounced, setDebounced] = useState('');
    const [data, setData] = useState(null);
    const [more, setMore] = useState(false);
    const [writing, setWriting] = useState(false);
    const toast = useToast();
    const latest = useRef(0);

    useEffect(() => {
        const t = setTimeout(() => setDebounced(query), 250);
        return () => clearTimeout(t);
    }, [query]);

    const load = useCallback(async (offset = 0) => {
        const ticket = ++latest.current;
        try {
            const page = await api.entries({ scope, source, q: debounced, limit: PAGE, offset });
            if (ticket !== latest.current) return;
            setData((prev) => (offset && prev ? { ...page, items: [...prev.items, ...page.items] } : page));
        } catch (e) {
            if (ticket !== latest.current) return;
            setData({ total: 0, items: [], by_scope: {} });
            toast.error('Could not read the notebook', e.message);
        }
    }, [scope, source, debounced, toast]);

    useEffect(() => { load(0); }, [load]);

    const loadMore = async () => {
        setMore(true);
        await load(data.items.length);
        setMore(false);
    };

    const remove = async (item) => {
        await api.deleteEntry(item.id);
        setData((d) => ({ ...d, total: d.total - 1, items: d.items.filter((m) => m.id !== item.id) }));
        onChanged?.();
    };

    const edit = async (item, text) => {
        const result = await api.editEntry(item.id, text);
        setData((d) => ({
            ...d, items: d.items.map((m) => (m.id === item.id ? { ...m, id: result.id ?? m.id, text, embedded: true } : m)),
        }));
        toast.success('Rewritten', 'She will recall the corrected version from now on.');
    };

    if (data === null) return <SectionSkeleton />;

    const counts = data.by_scope || {};
    const all = Object.values(counts).reduce((a, b) => a + b, 0);

    return (
        <div className="mx-auto w-full max-w-4xl space-y-2.5">
            <Glass quiet className="space-y-2.5 rounded-b3 p-3">
                <div className="flex flex-wrap items-center gap-2">
                    <SearchBox value={query} onChange={setQuery} icon={Search} placeholder="Find words in the notebook" className="min-w-0 flex-1" />
                    <Button size="sm" variant={writing ? 'primary' : 'outline'} onClick={() => setWriting((w) => !w)}>
                        <NotebookPen size={13} /> Write something down
                    </Button>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                    <Chips
                        value={scope}
                        onChange={setScope}
                        options={[
                            { value: '', label: 'Everything', count: all },
                            ...Object.entries(SCOPES).map(([value, s]) => ({ value, label: s.label, count: counts[value] || 0 })),
                        ]}
                    />
                    <Chips
                        value={source}
                        onChange={setSource}
                        className="ml-auto"
                        options={[
                            { value: '', label: 'Anyone' },
                            { value: 'person', label: 'Told to her' },
                            { value: 'bea', label: 'Her own words' },
                        ]}
                    />
                </div>
                {writing && <WriteDown onDone={() => { setWriting(false); load(0); onChanged?.(); }} />}
            </Glass>

            {data.items.length === 0 ? (
                <EmptyState icon={BookOpen} title={debounced || scope || source ? 'Nothing matches' : 'The notebook is empty'}>
                    {debounced || scope || source
                        ? 'Try fewer words or another filter.'
                        : 'Pages land here as she dreams: one diary page per session, a recap per conversation, a note per person.'}
                </EmptyState>
            ) : (
                <>
                    {byDay(data.items).map((group) => (
                        <section key={group.day} className="space-y-1">
                            <h3 className="sticky top-0 z-10 px-1 py-1 font-mono text-[10px] uppercase tracking-wider text-faint backdrop-blur-sm">
                                {group.day}
                            </h3>
                            <Glass quiet className="space-y-0.5 rounded-b3 p-1.5">
                                {group.items.map((item) => (
                                    <MemoryRow key={item.id} item={item} onSave={(t) => edit(item, t)} onDelete={() => remove(item)} />
                                ))}
                            </Glass>
                        </section>
                    ))}
                    <div className="flex items-center justify-center gap-3 py-2">
                        <span className="font-mono text-[10px] text-faint">{data.items.length} of {data.total}</span>
                        {data.items.length < data.total && (
                            <Button size="sm" variant="outline" onClick={loadMore} loading={more}>Load more</Button>
                        )}
                    </div>
                </>
            )}
        </div>
    );
}

/** One memory as a row, long ones folded. Shared with the person page. */
export function MemoryRow({ item, onSave, onDelete }) {
    const [open, setOpen] = useState(false);
    const long = item.text.length > 360;
    return (
        <EditableRow
            text={item.text}
            multiline
            onSave={onSave}
            onDelete={onDelete}
            confirmDelete={{
                title: `Delete this ${scopeLabel(item.scope)}?`,
                message: 'She will not recall it again. This cannot be undone.',
            }}
            meta={(
                <>
                    <Badge color="var(--cognition)">{scopeLabel(item.scope)}</Badge>
                    {item.source === 'bea' && <Badge color="var(--vital)">her own words</Badge>}
                    {item.who && <span>{item.who}</span>}
                    <span>{dayAndTime(item.created_at)}</span>
                    {item.similarity !== undefined && <span>{Math.round(item.similarity * 100)}% match</span>}
                    {item.embedded === false && <span style={{ color: 'var(--flux-err)' }}>not searchable yet</span>}
                </>
            )}
        >
            <p className="whitespace-pre-wrap text-[12.5px] leading-relaxed text-text">
                {open || !long ? item.text : `${item.text.slice(0, 360)}…`}
            </p>
            {long && (
                <button type="button" onClick={() => setOpen(!open)} className="mt-1 text-[11px] font-medium text-dim hover:text-text">
                    {open ? 'Show less' : 'Read all of it'}
                </button>
            )}
        </EditableRow>
    );
}

function WriteDown({ onDone }) {
    const [scope, setScope] = useState('diary');
    const [who, setWho] = useState('');
    const [text, setText] = useState('');
    const [busy, setBusy] = useState(false);
    const toast = useToast();

    const save = async () => {
        setBusy(true);
        try {
            const result = await api.addEntry({ scope, who, text });
            if (result.status === 'duplicate') toast.info('She already had that written down');
            else toast.success('Written down', 'She can recall it from now on.');
            onDone();
        } catch (e) {
            toast.error('Could not write it down', e.message);
        } finally {
            setBusy(false);
        }
    };

    return (
        <div className="space-y-2 rounded-b2 border border-line bg-fill p-3">
            <div className="grid gap-2 sm:grid-cols-[10rem_1fr]">
                <Select value={scope} onChange={(e) => setScope(e.target.value)} aria-label="Kind of memory">
                    {Object.entries(WRITABLE_SCOPES).map(([value, s]) => <option key={value} value={value}>{s.label}</option>)}
                </Select>
                <TextInput value={who} onChange={(e) => setWho(e.target.value)} placeholder="About whom (optional)" />
            </div>
            <TextArea
                rows={3}
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder="What she should remember, in plain words"
            />
            <div className="flex items-center justify-end gap-2">
                {busy && <Spinner size={14} />}
                <Button size="sm" variant="primary" onClick={save} disabled={text.trim().length < 8 || busy}>Save to memory</Button>
            </div>
        </div>
    );
}
