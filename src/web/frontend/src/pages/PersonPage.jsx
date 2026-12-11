import React, { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
    ArrowLeft, AtSign, BookOpen, Heart, ListChecks, MessageSquareQuote, Quote, StickyNote, Trash2, Unlink, User,
} from 'lucide-react';
import { api } from '../api';
import { compact, dayAndTime, relativeTime } from '../lib/format';
import { byDay, initials, platformLabel, platformsOf, warmthReading } from '../lib/memory';
import { useDialog } from '../state/DialogProvider';
import { useToast } from '../state/ToastProvider';
import { Glass } from '../components/glass/Glass';
import { Button, IconButton } from '../components/ui/controls';
import { Badge, EmptyState, Skeleton } from '../components/ui/feedback';
import { Slider } from '../components/ui/fields';
import { AddRow, EditableRow, Panel, WarmthBar } from './memory/parts';
import { MemoryRow } from './memory/NotebookSection';
import AgendaSection from './memory/AgendaSection';

// a card keeps its most recent facts and lets older ones go, so the prompt never fills up
const FACTS_KEPT = 12;

/**
 * Everything she knows about one person, on one page: the card she reads every
 * turn, every account it covers, every note and diary line that names them,
 * what they said to her and what she means to do with them. All of it editable.
 */
export default function PersonPage() {
    const { personId } = useParams();
    const [person, setPerson] = useState(null);
    const [missing, setMissing] = useState(false);
    const navigate = useNavigate();
    const dialog = useDialog();
    const toast = useToast();

    const load = useCallback(async (signal) => {
        try {
            setPerson(await api.person(personId, signal));
        } catch (e) {
            if (e.name === 'AbortError') return;
            if (e.status === 404) setMissing(true);
            else toast.error('Could not read this card', e.message);
        }
    }, [personId, toast]);

    useEffect(() => {
        const controller = new AbortController();
        setPerson(null);
        setMissing(false);
        load(controller.signal);
        return () => controller.abort();
    }, [load]);

    // every write answers with the whole card, so the page is always what is stored
    const apply = (promise) => promise.then(setPerson);

    const deleteCard = async () => {
        const ok = await dialog.confirm({
            title: `Delete ${person.name}'s card?`,
            message: 'Her facts and feelings about them go. Their accounts stay on the roster with their tallies, '
                + 'and the notes in her notebook stay too, so she may write a new card later.',
            confirmLabel: 'Delete card',
            danger: true,
        });
        if (!ok) return;
        try {
            await api.deletePerson(person.person_id);
            toast.success(`${person.name}'s card is gone`);
            navigate('/dashboard/memory');
        } catch (e) {
            toast.error('Could not delete the card', e.message);
        }
    };

    if (missing) {
        return (
            <EmptyState
                icon={User}
                title="This card is not there any more"
                action={<Button variant="outline" onClick={() => navigate('/dashboard/memory')}><ArrowLeft size={13} /> Everyone she knows</Button>}
            >
                It was deleted, or merged into another card.
            </EmptyState>
        );
    }

    if (person === null) {
        return (
            <div className="space-y-2.5">
                <Skeleton className="h-32" />
                <div className="grid gap-2.5 lg:grid-cols-[1.6fr_1fr]">
                    <Skeleton className="h-80" />
                    <Skeleton className="h-80" />
                </div>
            </div>
        );
    }

    const aliases = (person.names || []).filter((n) => n && n !== person.name);
    const jumps = [
        { id: 'facts', label: 'Facts', count: person.fact_rows.length },
        { id: 'notes', label: 'Notes', count: person.notes.length },
        { id: 'mentions', label: 'Mentions', count: person.mentions.length },
        { id: 'said', label: 'What they said', count: person.messages.length },
        { id: 'accounts', label: 'Accounts', count: person.accounts.length },
        { id: 'plans', label: 'Intentions', count: person.agenda.filter((a) => !a.done).length },
    ];

    return (
        <div className="h-full overflow-y-auto pr-0.5">
            <div className="space-y-2.5 pb-6">
                <Glass className="rounded-b3 p-5">
                    <Link to="/dashboard/memory" className="mb-3 inline-flex items-center gap-1.5 text-[11px] font-medium text-faint hover:text-text">
                        <ArrowLeft size={12} /> Everyone she knows
                    </Link>
                    <div className="flex flex-wrap items-start gap-4">
                        <span
                            className="grid h-14 w-14 shrink-0 place-items-center rounded-b3 font-display text-lg font-bold"
                            style={{ background: 'var(--cognition-soft)', color: 'var(--cognition)' }}
                        >
                            {initials(person.name)}
                        </span>
                        <div className="min-w-0 flex-1">
                            <NameEditor person={person} onSave={(name) => apply(api.updatePerson(person.person_id, { name }))} />
                            {aliases.length > 0 && (
                                <p className="mt-0.5 text-[12px] text-dim">also known as {aliases.join(', ')}</p>
                            )}
                            <div className="mt-2 flex flex-wrap items-center gap-1.5">
                                {platformsOf(person.identities).map((p) => <Badge key={p}>{platformLabel(p)}</Badge>)}
                                <span className="font-mono text-[10px] text-faint">
                                    card since {dayAndTime(person.created_at)} · updated {relativeTime(person.last_updated)}
                                </span>
                            </div>
                        </div>
                        <Button size="sm" variant="danger" onClick={deleteCard}><Trash2 size={12} /> Delete card</Button>
                    </div>

                    <nav className="mt-4 flex flex-wrap gap-1" aria-label="On this page">
                        {jumps.map((j) => (
                            <a
                                key={j.id}
                                href={`#${j.id}`}
                                onClick={(e) => {
                                    e.preventDefault();
                                    document.getElementById(j.id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                                }}
                                className="inline-flex h-7 items-center gap-1.5 rounded-full border border-line px-2.5 text-[11px] font-semibold text-dim hover:border-line-strong hover:text-text"
                            >
                                {j.label} <span className="tnum font-mono text-[10px] font-medium text-faint">{j.count}</span>
                            </a>
                        ))}
                    </nav>
                </Glass>

                <div className="grid items-start gap-2.5 lg:grid-cols-[1.6fr_1fr]">
                    <div className="space-y-2.5">
                        <Panel
                            icon={ListChecks}
                            tone="var(--cognition)"
                            title="What she knows about them"
                            hint={`The card she reads every time they speak. She keeps the ${FACTS_KEPT} most recent facts.`}
                            count={person.fact_rows.length}
                            bodyClassName="space-y-0.5"
                        >
                            <span id="facts" className="block scroll-mt-4" />
                            {person.fact_rows.length === 0 && <p className="py-3 text-center text-[12px] text-faint">No facts yet.</p>}
                            {person.fact_rows.map((fact) => (
                                <EditableRow
                                    key={fact.id}
                                    text={fact.text}
                                    onSave={(text) => apply(api.editPersonFact(person.person_id, fact.id, text))}
                                    onDelete={() => apply(api.deletePersonFact(person.person_id, fact.id))}
                                    meta={(
                                        <>
                                            <span>{sourceLabel(fact.source)}</span>
                                            <span>{relativeTime(fact.created_at)}</span>
                                        </>
                                    )}
                                />
                            ))}
                            <AddRow className="pt-2" placeholder={`Something true about ${person.name}`} onAdd={(text) => apply(api.addPersonFact(person.person_id, text))} />
                        </Panel>

                        <MemoryList
                            id="notes"
                            icon={StickyNote}
                            title="Notes about them"
                            hint="What the dream pass wrote about them in her notebook, one note per night they came up."
                            items={person.notes}
                            empty="No notes in her notebook yet."
                            reload={() => load()}
                        />

                        <MemoryList
                            id="mentions"
                            icon={BookOpen}
                            title="Where they come up"
                            hint={`Diary pages and recaps that name them (${person.names.join(', ')}).`}
                            items={person.mentions}
                            empty="No diary page or recap names them yet."
                            reload={() => load()}
                        />

                        <Panel
                            icon={MessageSquareQuote}
                            title="What they said to her"
                            hint="Their latest lines, from every account on this card."
                            count={person.messages.length}
                            bodyClassName="space-y-3"
                        >
                            <span id="said" className="block scroll-mt-4" />
                            {person.messages.length === 0 && <p className="py-3 text-center text-[12px] text-faint">Nothing on record.</p>}
                            {byDay([...person.messages].reverse(), 'ts').map((group) => (
                                <div key={group.day}>
                                    <p className="mb-1 font-mono text-[10px] uppercase tracking-wider text-faint">{group.day}</p>
                                    <ul className="space-y-1">
                                        {group.items.map((m) => (
                                            <li key={m.id} className="flex gap-2.5 rounded-b2 px-2 py-1.5 hover:bg-fill">
                                                <Quote size={11} className="mt-1 shrink-0 text-faint" />
                                                <div className="min-w-0 flex-1">
                                                    <p className="whitespace-pre-wrap break-words text-[12.5px] leading-snug text-text">{m.content}</p>
                                                    <p className="mt-0.5 font-mono text-[10px] text-faint">
                                                        {new Date(m.ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                                                        {' · '}{platformLabel(m.platform)}{m.name ? ` as ${m.name}` : ''}
                                                    </p>
                                                </div>
                                            </li>
                                        ))}
                                    </ul>
                                </div>
                            ))}
                        </Panel>
                    </div>

                    <div className="space-y-2.5 lg:sticky lg:top-0">
                        <FeelingPanel person={person} apply={apply} />
                        <AccountsPanel person={person} apply={apply} />
                        <div id="plans" className="scroll-mt-4">
                            <AgendaSection personId={person.person_id} compact onChanged={() => load()} />
                        </div>
                    </div>
                </div>
            </div>
        </div>
    );
}

function sourceLabel(source) {
    return { owner: 'written by you', seed: 'from when she met them', bea: 'she noted it', dreamer: 'from a dream' }[source] || source;
}

function NameEditor({ person, onSave }) {
    return (
        <EditableRow text={person.name} onSave={onSave} className="-mx-2.5 -my-1.5 px-2.5 py-1.5">
            <h1 className="truncate font-display text-[22px] font-bold leading-tight text-text">{person.name}</h1>
        </EditableRow>
    );
}

function MemoryList({ id, icon, title, hint, items, empty, reload }) {
    const toast = useToast();
    return (
        <Panel icon={icon} title={title} hint={hint} count={items.length} bodyClassName="space-y-0.5">
            <span id={id} className="block scroll-mt-4" />
            {items.length === 0 && <p className="py-3 text-center text-[12px] text-faint">{empty}</p>}
            {items.map((item) => (
                <MemoryRow
                    key={item.id}
                    item={item}
                    onSave={async (text) => { await api.editEntry(item.id, text); toast.success('Rewritten'); reload(); }}
                    onDelete={async () => { await api.deleteEntry(item.id); reload(); }}
                />
            ))}
        </Panel>
    );
}

function FeelingPanel({ person, apply }) {
    const [warmth, setWarmth] = useState(person.warmth);
    useEffect(() => setWarmth(person.warmth), [person.warmth]);
    const changed = Math.abs(warmth - person.warmth) > 0.01;
    const save = (patch) => apply(api.updatePerson(person.person_id, patch));

    return (
        <Panel icon={Heart} tone="var(--vital)" title="How she feels about them" bodyClassName="space-y-3">
            <div>
                <p className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-faint">Her settled opinion</p>
                <EditableRow text={person.attitude || ''} multiline onSave={(attitude) => save({ attitude })} className="-mx-2.5">
                    {person.attitude
                        ? <p className="text-[12.5px] italic leading-snug text-text">“{person.attitude}”</p>
                        : <p className="text-[12px] text-faint">No opinion yet. Hover to write one.</p>}
                </EditableRow>
            </div>
            <div>
                <p className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-faint">Lately</p>
                <WarmthBar reading={warmthReading(person.warmth)} />
                {person.mood && <p className="mt-1.5 text-[12px] italic text-dim">{person.mood}</p>}
                <div className="mt-3 rounded-b2 border border-line bg-fill p-2.5">
                    <Slider
                        label="Set how she stands with them"
                        min={-1}
                        max={1}
                        step={0.05}
                        value={warmth}
                        onChange={setWarmth}
                        format={(v) => warmthReading(v).label}
                    />
                    <p className="mt-1.5 text-[10.5px] leading-snug text-faint">It fades back toward neutral over the following days, as it does on its own.</p>
                    {changed && (
                        <div className="mt-2 flex justify-end gap-1.5">
                            <Button size="sm" variant="ghost" onClick={() => setWarmth(person.warmth)}>Reset</Button>
                            <Button size="sm" variant="primary" onClick={() => save({ warmth })}>Set</Button>
                        </div>
                    )}
                </div>
            </div>
            <div>
                <p className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-faint">Why she keeps a card</p>
                <EditableRow text={person.reason || ''} onSave={(reason) => save({ reason })} className="-mx-2.5">
                    <p className="text-[12px] text-dim">{person.reason || 'No reason written.'}</p>
                </EditableRow>
            </div>
        </Panel>
    );
}

function AccountsPanel({ person, apply }) {
    const dialog = useDialog();
    const toast = useToast();

    const unlink = async (account) => {
        const ok = await dialog.confirm({
            title: `Take ${account.name || account.identity} off this card?`,
            message: 'Use this when two different people were put on one card. The account stays on the roster as '
                + 'someone she has met, with its tally, and can earn a card of its own.',
            confirmLabel: 'Take it off',
            danger: true,
        });
        if (!ok) return;
        try {
            await apply(api.unlinkAccount(person.person_id, account.identity));
        } catch (e) {
            toast.error('Could not take it off', e.message);
        }
    };

    return (
        <Panel icon={AtSign} title="Accounts" hint="Every account she knows is this person." count={person.accounts.length} bodyClassName="space-y-1">
            <span id="accounts" className="block scroll-mt-4" />
            {person.accounts.length === 0 && <p className="py-3 text-center text-[12px] text-faint">No account is linked.</p>}
            {person.accounts.map((a) => (
                <div key={a.identity} className="group flex items-start gap-2.5 rounded-b2 border border-line bg-fill px-2.5 py-2">
                    <div className="min-w-0 flex-1">
                        <p className="flex items-center gap-2 text-[12.5px] text-text">
                            <span className="truncate">{a.name || a.identity}</span>
                            <Badge>{platformLabel(a.platform)}</Badge>
                            {a.marked && <Badge color="var(--vital)">noticed</Badge>}
                        </p>
                        <p className="truncate font-mono text-[10px] text-faint">{a.identity}</p>
                        <p className="mt-1 font-mono text-[10px] text-faint">
                            {compact(a.message_count)} messages
                            {a.donation_total > 0 && ` · ${a.donation_total.toFixed(2)} donated`}
                            {' · '}first {relativeTime(a.first_seen)} · last {relativeTime(a.last_seen)}
                        </p>
                    </div>
                    {person.accounts.length > 1 && (
                        <IconButton size="sm" label="Not the same person: take it off" onClick={() => unlink(a)}>
                            <Unlink size={12} />
                        </IconButton>
                    )}
                </div>
            ))}
        </Panel>
    );
}
