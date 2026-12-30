import React, { useCallback, useEffect, useRef, useState } from 'react';
import { BookOpen, NotebookPen, Search, Star } from 'lucide-react';
import { api, last } from '../../api';
import { cn } from '../../lib/cn';
import { dayAndTime } from '../../lib/format';
import { byDay, isStarred, SCOPES, scopeLabel, WRITABLE_SCOPES } from '../../lib/memory';
import { useToast } from '../../state/ToastProvider';
import { Glass } from '../../components/glass/Glass';
import { Button } from '../../components/ui/controls';
import { Badge, EmptyState, Spinner } from '../../components/ui/feedback';
import { Select, TextArea, TextInput } from '../../components/ui/fields';
import { Chips, EditableRow, SearchBox, SectionSkeleton } from './parts';
import { t } from '../../i18n/index.js';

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
    const [data, setData] = useState(() => last(() => api.entries({ limit: PAGE })) ?? null);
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
            setData((was) => was ?? { total: 0, items: [], by_scope: {} });
            toast.error(t('memoryNotebook.couldNotReadTheNotebook'), e.message);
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
        toast.success(t('common.rewritten'), t('memoryNotebook.sheWillRecallTheCorrected'));
    };

    const star = async (item, starred) => {
        await api.starEntry(item.id, starred);
        setData((d) => ({ ...d, items: d.items.map((m) => (m.id === item.id ? { ...m, importance: starred ? 1 : 0.5 } : m)) }));
    };

    if (data === null) return <SectionSkeleton />;

    const counts = data.by_scope || {};
    const all = Object.values(counts).reduce((a, b) => a + b, 0);

    return (
        <div className="mx-auto w-full max-w-4xl space-y-2.5">
            <Glass quiet className="space-y-2.5 rounded-b3 p-3">
                <div className="flex flex-wrap items-center gap-2">
                    <SearchBox value={query} onChange={setQuery} icon={Search} placeholder={t('memoryNotebook.findWordsInTheNotebook')} className="min-w-0 flex-1" />
                    <Button size="sm" variant={writing ? 'primary' : 'outline'} onClick={() => setWriting((w) => !w)}>
                        <NotebookPen size={13} /> {t('memoryNotebook.writeSomethingDown')}
                    </Button>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                    <Chips
                        value={scope}
                        onChange={setScope}
                        options={[
                            { value: '', label: t('memoryNotebook.everything'), count: all },
                            ...Object.entries(SCOPES).map(([value, s]) => ({ value, label: s.label, count: counts[value] || 0 })),
                        ]}
                    />
                    <Chips
                        value={source}
                        onChange={setSource}
                        className="ml-auto"
                        options={[
                            { value: '', label: t('memoryNotebook.anyone') },
                            { value: 'person', label: t('memoryNotebook.toldToHer') },
                            { value: 'bea', label: t('memoryNotebook.herOwnWords') },
                        ]}
                    />
                </div>
                {writing && <WriteDown onDone={() => { setWriting(false); load(0); onChanged?.(); }} />}
            </Glass>

            {data.items.length === 0 ? (
                <EmptyState icon={BookOpen} title={debounced || scope || source ? t('memoryNotebook.nothingMatches') : t('memoryNotebook.theNotebookIsEmpty')}>
                    {debounced || scope || source
                        ? t('memoryNotebook.tryFewerWordsOrAnother')
                        : t('memoryNotebook.pagesLandHereAsShe')}
                </EmptyState>
            ) : (
                <>
                    {byDay(data.items).map((group) => (
                        <section key={group.day} className="space-y-1">
                            <h3 className="sticky top-0 z-10 px-1 py-1 eyebrow text-faint backdrop-blur-sm">
                                {group.day}
                            </h3>
                            <Glass quiet className="space-y-0.5 rounded-b3 p-1.5">
                                {group.items.map((item) => (
                                    <MemoryRow key={item.id} item={item} onSave={(t) => edit(item, t)} onDelete={() => remove(item)} onStar={(on) => star(item, on)} />
                                ))}
                            </Glass>
                        </section>
                    ))}
                    <div className="flex items-center justify-center gap-3 py-2">
                        <span className="font-mono text-[11px] text-faint">{t('memoryNotebook.of', { count: data.items.length, total: data.total })}</span>
                        {data.items.length < data.total && (
                            <Button size="sm" variant="outline" onClick={loadMore} loading={more}>{t('memoryNotebook.loadMore')}</Button>
                        )}
                    </div>
                </>
            )}
        </div>
    );
}

/** One memory as a row, long ones folded. Shared with the person page. */
export function MemoryRow({ item, onSave, onDelete, onStar }) {
    const [open, setOpen] = useState(false);
    const long = item.text.length > 360;
    return (
        <EditableRow
            text={item.text}
            multiline
            onSave={onSave}
            onDelete={onDelete}
            confirmDelete={{
                title: t('memoryNotebook.deleteThis', { scope: scopeLabel(item.scope) }),
                message: t('memoryNotebook.sheWillNotRecallIt'),
            }}
            meta={(
                <>
                    {onStar && item.importance !== undefined && <StarButton on={isStarred(item)} onChange={onStar} />}
                    <Badge color="var(--cognition)">{scopeLabel(item.scope)}</Badge>
                    {item.source === 'bea' && <Badge color="var(--vital)">{t('memoryNotebook.herOwnWords2')}</Badge>}
                    {item.who && <span>{item.who}</span>}
                    <span>{dayAndTime(item.created_at)}</span>
                    {item.similarity !== undefined && <span>{t('memoryNotebook.match', { value: Math.round(item.similarity * 100) })}</span>}
                    {item.embedded === false && <span style={{ color: 'var(--flux-err)' }}>{t('memoryNotebook.notSearchableYet')}</span>}
                </>
            )}
        >
            <p className="whitespace-pre-wrap text-[12.5px] leading-relaxed text-text">
                {open || !long ? item.text : `${item.text.slice(0, 360)}…`}
            </p>
            {long && (
                <button type="button" onClick={() => setOpen(!open)} className="mt-1 text-[12px] font-medium text-dim hover:text-text">
                    {open ? t('memoryNotebook.showLess') : t('memoryNotebook.readAllOfIt')}
                </button>
            )}
        </EditableRow>
    );
}

/** This one matters: it comes back first and does not fade. */
function StarButton({ on, onChange }) {
    const [busy, setBusy] = useState(false);
    const toast = useToast();
    const toggle = async () => {
        setBusy(true);
        try {
            await onChange(!on);
        } catch (e) {
            toast.error(t('memoryParts.couldNotSaveTheChange'), e.message);
        } finally {
            setBusy(false);
        }
    };
    const label = on ? t('memoryNotebook.oneLikeTheOthers') : t('memoryNotebook.thisOneMatters');
    return (
        <button
            type="button" onClick={toggle} disabled={busy} aria-pressed={on} aria-label={label} title={label}
            className={cn('-m-1 rounded-full p-1 transition-colors', on ? 'text-vital' : 'text-faint hover:text-text')}
        >
            <Star size={13} fill={on ? 'currentColor' : 'none'} />
        </button>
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
            if (result.status === 'duplicate') toast.info(t('memoryNotebook.sheAlreadyHadThatWritten'));
            else toast.success(t('memoryNotebook.writtenDown'), t('memoryNotebook.sheCanRecallItFrom'));
            onDone();
        } catch (e) {
            toast.error(t('memoryNotebook.couldNotWriteItDown'), e.message);
        } finally {
            setBusy(false);
        }
    };

    return (
        <div className="space-y-2 rounded-b2 border border-line bg-fill p-3">
            <div className="grid gap-2 sm:grid-cols-[10rem_1fr]">
                <Select value={scope} onChange={(e) => setScope(e.target.value)} aria-label={t('memoryNotebook.kindOfMemory')}>
                    {Object.entries(WRITABLE_SCOPES).map(([value, s]) => <option key={value} value={value}>{s.label}</option>)}
                </Select>
                <TextInput value={who} onChange={(e) => setWho(e.target.value)} placeholder={t('memoryNotebook.aboutWhomOptional')} />
            </div>
            <TextArea
                rows={3}
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder={t('memoryNotebook.whatSheShouldRememberIn')}
            />
            <div className="flex items-center justify-end gap-2">
                {busy && <Spinner size={14} />}
                <Button size="sm" variant="primary" onClick={save} disabled={text.trim().length < 8 || busy}>{t('memoryNotebook.saveToMemory')}</Button>
            </div>
        </div>
    );
}
