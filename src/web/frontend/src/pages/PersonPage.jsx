import React, { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
    ArrowLeft, AtSign, BookOpen, Combine, Heart, History, ListChecks, MessageSquareQuote, Quote, RotateCcw, StickyNote, Tag, Trash2, Unlink, User, X,
} from 'lucide-react';
import { api, last } from '../api';
import { compact, dayAndTime, relativeTime } from '../lib/format';
import { byDay, initials, matchesPerson, platformLabel, platformsOf, WARMTH_CHOICES } from '../lib/memory';
import { useDialog } from '../state/DialogProvider';
import { useToast } from '../state/ToastProvider';
import { Glass } from '../components/glass/Glass';
import { Button, IconButton } from '../components/ui/controls';
import { Badge, EmptyState, Skeleton } from '../components/ui/feedback';
import { Modal } from '../components/ui/Modal';
import { AddRow, Chips, EditableRow, Panel } from './memory/parts';
import { MemoryRow } from './memory/NotebookSection';
import AgendaSection from './memory/AgendaSection';
import { locale, t } from '../i18n/index.js';

/**
 * Everything she knows about one person, on one page: the card she reads every
 * turn, every account it covers, every note and diary line that names them,
 * what they said to her and what she means to do with them. All of it editable.
 */
export default function PersonPage() {
    const { personId } = useParams();
    const [person, setPerson] = useState(() => last(() => api.person(personId)) ?? null);
    const [missing, setMissing] = useState(false);
    const [merging, setMerging] = useState(false);
    const [showPast, setShowPast] = useState(false);
    const navigate = useNavigate();
    const dialog = useDialog();
    const toast = useToast();

    const load = useCallback(async (signal) => {
        try {
            setPerson(await api.person(personId, signal));
        } catch (e) {
            if (e.name === 'AbortError') return;
            if (e.status === 404) setMissing(true);
            else toast.error(t('person.couldNotReadThisCard'), e.message);
        }
    }, [personId, toast]);

    useEffect(() => {
        const controller = new AbortController();
        setPerson(last(() => api.person(personId)) ?? null);
        setMissing(false);
        load(controller.signal);
        return () => controller.abort();
    }, [load]);

    // every write answers with the whole card, so the page is always what is stored
    const apply = (promise) => promise.then(setPerson);
    const endFact = (fact, ended) => apply(api.endPersonFact(person.person_id, fact.id, ended))
        .catch((e) => toast.error(t('memoryParts.couldNotSaveTheChange'), e.message));

    const deleteCard = async () => {
        const ok = await dialog.confirm({
            title: t('person.deleteSCard', { name: person.name }),
            message: t('person.herFactsAndFeelingsAbout'),
            confirmLabel: t('person.deleteCard'),
            danger: true,
        });
        if (!ok) return;
        try {
            await api.deletePerson(person.person_id);
            toast.success(t('person.sCardIsGone', { name: person.name }));
            navigate('/dashboard/memory');
        } catch (e) {
            toast.error(t('person.couldNotDeleteTheCard'), e.message);
        }
    };

    if (missing) {
        return (
            <EmptyState
                icon={User}
                title={t('person.thisCardIsNotThere')}
                action={<Button variant="outline" onClick={() => navigate('/dashboard/memory')}><ArrowLeft size={13} /> {t('person.everyoneSheKnows')}</Button>}
            >
                {t('person.itWasDeletedOrMerged')}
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
    const facts = person.fact_rows.filter((f) => !f.ended_at);
    const past = person.fact_rows.filter((f) => f.ended_at);
    const jumps = [
        { id: 'facts', label: t('person.facts'), count: facts.length },
        { id: 'notes', label: t('person.notes'), count: person.notes.length },
        { id: 'mentions', label: t('person.mentions'), count: person.mentions.length },
        { id: 'said', label: t('person.whatTheySaid'), count: person.messages.length },
        { id: 'accounts', label: t('person.accounts'), count: person.accounts.filter((a) => a.platform !== 'named').length },
        { id: 'plans', label: t('common.intentions'), count: person.agenda.filter((a) => !a.done).length },
    ];

    return (
        <div className="h-full overflow-y-auto pr-0.5">
            <div className="space-y-2.5 pb-6">
                <Glass className="rounded-b3 p-5">
                    <Link to="/dashboard/memory" className="mb-3 inline-flex items-center gap-1.5 text-[12px] font-medium text-faint hover:text-text">
                        <ArrowLeft size={12} /> {t('person.everyoneSheKnows')}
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
                                <p className="mt-0.5 text-[12px] text-dim">{t('person.alsoKnownAs', { value: aliases.join(', ') })}</p>
                            )}
                            <div className="mt-2 flex flex-wrap items-center gap-1.5">
                                {platformsOf(person.identities).map((p) => <Badge key={p}>{platformLabel(p)}</Badge>)}
                                <span className="font-mono text-[11px] text-faint">
                                    {t('person.cardSinceUpdated', { created_at: dayAndTime(person.created_at), last_updated: relativeTime(person.last_updated) })}
                                </span>
                            </div>
                        </div>
                        <div className="flex gap-1.5">
                            <Button size="sm" variant="outline" onClick={() => setMerging(true)} title={t('person.anotherCardIsTheSame')}>
                                <Combine size={12} /> {t('person.mergeACardIn')}
                            </Button>
                            <Button size="sm" variant="danger" onClick={deleteCard}><Trash2 size={12} /> {t('person.deleteCard')}</Button>
                        </div>
                    </div>

                    <nav className="mt-4 flex flex-wrap gap-1" aria-label={t('person.onThisPage')}>
                        {jumps.map((j) => (
                            <a
                                key={j.id}
                                href={`#${j.id}`}
                                onClick={(e) => {
                                    e.preventDefault();
                                    document.getElementById(j.id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                                }}
                                className="inline-flex h-7 items-center gap-1.5 rounded-full border border-line px-2.5 text-[12px] font-semibold text-dim hover:border-line-strong hover:text-text"
                            >
                                {j.label} <span className="tnum font-mono text-[11px] font-medium text-faint">{j.count}</span>
                            </a>
                        ))}
                    </nav>
                </Glass>

                <div className="grid items-start gap-2.5 lg:grid-cols-[1.6fr_1fr]">
                    <div className="space-y-2.5">
                        <Panel
                            icon={ListChecks}
                            tone="var(--cognition)"
                            title={t('person.whatSheKnowsAboutThem')}
                            hint={t('person.theCardSheReadsEvery')}
                            count={facts.length}
                            bodyClassName="space-y-0.5"
                        >
                            <span id="facts" className="block scroll-mt-4" />
                            {facts.length === 0 && <p className="py-3 text-center text-[12px] text-faint">{t('person.noFactsYet')}</p>}
                            {facts.map((fact) => (
                                <EditableRow
                                    key={fact.id}
                                    text={fact.text}
                                    onSave={(text) => apply(api.editPersonFact(person.person_id, fact.id, text))}
                                    onDelete={() => apply(api.deletePersonFact(person.person_id, fact.id))}
                                    meta={(
                                        <>
                                            <span>{sourceLabel(fact.source)}</span>
                                            <span>{relativeTime(fact.created_at)}</span>
                                            <FactSwitch onClick={() => endFact(fact, true)}><History size={9} /> {t('person.notTrueAnyMore')}</FactSwitch>
                                        </>
                                    )}
                                />
                            ))}
                            <AddRow className="pt-2" placeholder={t('person.somethingTrueAbout', { name: person.name })} onAdd={(text) => apply(api.addPersonFact(person.person_id, text))} />
                            {past.length > 0 && (
                                <div className="pt-2 text-center">
                                    <Button size="sm" variant="ghost" onClick={() => setShowPast(!showPast)} aria-expanded={showPast}>
                                        {showPast ? t('common.hide') : t('common.show')} {t('person.onceTrue', { count: past.length })}
                                    </Button>
                                </div>
                            )}
                            {showPast && past.map((fact) => {
                                const now = person.fact_rows.find((other) => other.id === fact.replaced_by);
                                return (
                                    <EditableRow
                                        key={fact.id}
                                        text={fact.text}
                                        className="opacity-70"
                                        onDelete={() => apply(api.deletePersonFact(person.person_id, fact.id))}
                                        meta={(
                                            <>
                                                <span>{t('person.untilWhen', { ended: relativeTime(fact.ended_at) })}</span>
                                                {now && <span>{t('person.now', { text: now.text })}</span>}
                                                <FactSwitch onClick={() => endFact(fact, false)}><RotateCcw size={9} /> {t('person.stillTrue')}</FactSwitch>
                                            </>
                                        )}
                                    />
                                );
                            })}
                        </Panel>

                        <MemoryList
                            id="notes"
                            icon={StickyNote}
                            title={t('person.notesAboutThem')}
                            hint={t('person.whatTheDreamPassWrote')}
                            items={person.notes}
                            empty={t('person.noNotesInHerNotebook')}
                            reload={() => load()}
                        />

                        <MemoryList
                            id="mentions"
                            icon={BookOpen}
                            title={t('person.whereTheyComeUp')}
                            hint={t('person.diaryPagesAndRecapsThat', { value: person.names.join(', ') })}
                            items={person.mentions}
                            empty={t('person.noDiaryPageOrRecap')}
                            reload={() => load()}
                        />

                        <Panel
                            icon={MessageSquareQuote}
                            title={t('person.whatTheySaidToHer')}
                            hint={t('person.theirLatestLinesFromEvery')}
                            count={person.messages.length}
                            bodyClassName="space-y-3"
                        >
                            <span id="said" className="block scroll-mt-4" />
                            {person.messages.length === 0 && <p className="py-3 text-center text-[12px] text-faint">{t('person.nothingOnRecord')}</p>}
                            {byDay([...person.messages].reverse(), 'ts').map((group) => (
                                <div key={group.day}>
                                    <p className="mb-1 eyebrow text-faint">{group.day}</p>
                                    <ul className="space-y-1">
                                        {group.items.map((m) => (
                                            <li key={m.id} className="flex gap-2.5 rounded-b2 px-2 py-1.5 hover:bg-fill">
                                                <Quote size={11} className="mt-1 shrink-0 text-faint" />
                                                <div className="min-w-0 flex-1">
                                                    <p className="whitespace-pre-wrap break-words text-[12.5px] leading-snug text-text">{m.content}</p>
                                                    <p className="mt-0.5 font-mono text-[11px] text-faint">
                                                        {new Date(m.ts * 1000).toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit' })}
                                                        {' · '}{platformLabel(m.platform)}{m.name ? ` ${t('person.as', { name: m.name })}` : ''}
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
                        <AliasPanel person={person} apply={apply} reload={() => load()} />
                        <AccountsPanel person={person} apply={apply} />
                        <div id="plans" className="scroll-mt-4">
                            <AgendaSection personId={person.person_id} personName={person.name} compact onChanged={() => load()} />
                        </div>
                    </div>
                </div>
            </div>
            <MergeDialog open={merging} person={person} onClose={() => setMerging(false)} onMerged={() => { setMerging(false); load(); }} />
        </div>
    );
}

function FactSwitch({ onClick, children }) {
    return (
        <button type="button" onClick={onClick} className="inline-flex items-center gap-1 rounded-full border border-line px-1.5 py-px hover:border-line-strong hover:text-text">
            {children}
        </button>
    );
}

function sourceLabel(source) {
    return { owner: t('person.writtenByYou'), seed: t('person.fromWhenSheMetThem'), bea: t('person.sheNotedIt'), dreamer: t('person.fromADream') }[source] || source;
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
                    onSave={async (text) => { await api.editEntry(item.id, text); toast.success(t('common.rewritten')); reload(); }}
                    onDelete={async () => { await api.deleteEntry(item.id); reload(); }}
                    onStar={async (on) => { await api.starEntry(item.id, on); reload(); }}
                />
            ))}
        </Panel>
    );
}

function FeelingPanel({ person, apply }) {
    const [chosen, setChosen] = useState(null);
    const save = (patch) => apply(api.updatePerson(person.person_id, patch));

    return (
        <Panel icon={Heart} tone="var(--vital)" title={t('person.howSheFeelsAboutThem')} bodyClassName="space-y-3">
            <div>
                <p className="mb-1 eyebrow text-faint">{t('person.herSettledOpinion')}</p>
                <EditableRow text={person.attitude || ''} multiline onSave={(attitude) => save({ attitude })} className="-mx-2.5">
                    {person.attitude
                        ? <p className="text-[12.5px] italic leading-snug text-text">“{person.attitude}”</p>
                        : <p className="text-[12px] text-faint">{t('person.noOpinionYetHoverTo')}</p>}
                </EditableRow>
            </div>
            <div>
                <p className="mb-1 eyebrow text-faint">{t('person.lately')}</p>
                <p className="text-[12.5px] italic text-dim">{person.mood || t('person.nothingInParticularNeutral')}</p>
                {person.mood_why && <p className="mt-0.5 text-[12px] text-faint">{t('person.over', { mood_why: person.mood_why })}</p>}
                <div className="mt-2.5 rounded-b2 border border-line bg-fill p-2.5">
                    <p className="mb-2 text-[12px] text-dim">{t('person.setHowSheStandsWith')}</p>
                    <Chips
                        value={chosen}
                        onChange={async (value) => {
                            setChosen(value);
                            await save({ warmth: value });
                        }}
                        options={WARMTH_CHOICES.map((c) => ({ value: c.value, label: c.label }))}
                    />
                    <p className="mt-2 text-[10.5px] leading-snug text-faint">{t('person.itFadesBackTowardNeutral')}</p>
                </div>
            </div>
            <div>
                <p className="mb-1 eyebrow text-faint">{t('person.whySheKeepsACard')}</p>
                <EditableRow text={person.reason || ''} onSave={(reason) => save({ reason })} className="-mx-2.5">
                    <p className="text-[12px] text-dim">{person.reason || t('person.noReasonWritten')}</p>
                </EditableRow>
            </div>
        </Panel>
    );
}

function AccountsPanel({ person, apply }) {
    const accounts = person.accounts.filter((a) => a.platform !== 'named');
    const dialog = useDialog();
    const toast = useToast();

    const unlink = async (account) => {
        const ok = await dialog.confirm({
            title: t('person.takeOffThisCard', { value: account.name || account.identity }),
            message: t('person.useThisWhenTwoDifferent'),
            confirmLabel: t('person.takeItOff'),
            danger: true,
        });
        if (!ok) return;
        try {
            await apply(api.unlinkAccount(person.person_id, account.identity));
        } catch (e) {
            toast.error(t('person.couldNotTakeItOff'), e.message);
        }
    };

    return (
        <Panel icon={AtSign} title={t('person.accounts')} hint={t('person.everyAccountSheKnowsIs')} count={accounts.length} bodyClassName="space-y-1">
            <span id="accounts" className="block scroll-mt-4" />
            {accounts.length === 0 && <p className="py-3 text-center text-[12px] text-faint">{t('person.noAccountIsLinkedShe')}</p>}
            {accounts.map((a) => (
                <div key={a.identity} className="group flex items-start gap-2.5 rounded-b2 border border-line bg-fill px-2.5 py-2">
                    <div className="min-w-0 flex-1">
                        <p className="flex items-center gap-2 text-[12.5px] text-text">
                            <span className="truncate">{a.name || a.identity}</span>
                            <Badge>{platformLabel(a.platform)}</Badge>
                            {a.marked && <Badge color="var(--vital)">{t('person.noticed')}</Badge>}
                        </p>
                        <p className="truncate font-mono text-[11px] text-faint">{a.identity}</p>
                        <p className="mt-1 font-mono text-[11px] text-faint">
                            {t('person.messages', { count: a.message_count, messages: compact(a.message_count) })}
                            {a.donation_total > 0 && ` · ${t('person.donated', { value: a.donation_total.toFixed(2) })}`}
                            {' · '}{t('person.firstLast', { first_seen: relativeTime(a.first_seen), last_seen: relativeTime(a.last_seen) })}
                        </p>
                    </div>
                    {accounts.length > 1 && (
                        <IconButton size="sm" label={t('person.notTheSamePersonTake')} onClick={() => unlink(a)}>
                            <Unlink size={12} />
                        </IconButton>
                    )}
                </div>
            ))}
        </Panel>
    );
}

/** The other names a card answers to: a nickname, an old username, a name in-game. */
function AliasPanel({ person, apply, reload }) {
    const toast = useToast();
    const aliases = person.accounts.filter((a) => a.platform === 'named');
    const accountNames = person.accounts.filter((a) => a.platform !== 'named' && a.name && a.name !== person.name);

    return (
        <Panel icon={Tag} title={t('person.namesSheKnowsThemBy')} hint={t('person.anyOfTheseSaidIn')} count={aliases.length + accountNames.length} bodyClassName="space-y-2">
            <div className="flex flex-wrap gap-1.5">
                {accountNames.map((a) => (
                    <span key={a.identity} className="inline-flex h-7 items-center gap-1.5 rounded-full border border-line px-2.5 text-[12px] text-dim" title={t('person.account', { platform: platformLabel(a.platform) })}>
                        {a.name} <span className="text-[12px] text-faint">{platformLabel(a.platform)}</span>
                    </span>
                ))}
                {aliases.map((a) => (
                    <span key={a.identity} className="inline-flex h-7 items-center gap-1 rounded-full border border-line-strong bg-fill-2 pl-2.5 pr-1 text-[12px] text-text">
                        {a.name}
                        <button
                            type="button"
                            aria-label={t('person.forgetTheName', { name: a.name })}
                            title={t('person.forgetThisName')}
                            onClick={() => apply(api.unlinkAccount(person.person_id, a.identity)).catch((e) => toast.error(t('person.couldNotRemoveIt'), e.message))}
                            className="grid h-5 w-5 place-items-center rounded-full text-faint hover:bg-fill-3 hover:text-text"
                        >
                            <X size={10} />
                        </button>
                    </span>
                ))}
                {aliases.length + accountNames.length === 0 && <p className="text-[12px] text-faint">{t('person.only', { name: person.name })}</p>}
            </div>
            <AddRow
                placeholder={t('person.anotherNameTheyGoBy')}
                onAdd={async (name) => {
                    await api.mergePeople(person.person_id, [], [name]);
                    reload();
                }}
            />
        </Panel>
    );
}

/** Two cards, one human: pick the ones to fold into this card. */
function MergeDialog({ open, person, onClose, onMerged }) {
    const [people, setPeople] = useState([]);
    const [query, setQuery] = useState('');
    const [chosen, setChosen] = useState([]);
    const [busy, setBusy] = useState(false);
    const toast = useToast();

    useEffect(() => {
        if (!open) return;
        setChosen([]);
        setQuery('');
        api.people().then(setPeople).catch((e) => toast.error(t('person.couldNotReadHerCards'), e.message));
    }, [open, toast]);

    const others = people.filter((p) => p.person_id !== person.person_id && matchesPerson(p, query));
    const toggle = (id) => setChosen((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]));

    const merge = async () => {
        setBusy(true);
        try {
            await api.mergePeople(person.person_id, chosen, []);
            toast.success(t('person.mergedInto', { name: person.name }), t('person.theirFactsAccountsAndNames'));
            onMerged();
        } catch (e) {
            toast.error(t('person.couldNotMerge'), e.message);
        } finally {
            setBusy(false);
        }
    };

    return (
        <Modal
            open={open}
            onClose={onClose}
            title={t('person.mergeCardsInto', { name: person.name })}
            description={t('person.pickTheCardsThatAre')}
            footer={(
                <>
                    <Button variant="ghost" onClick={onClose}>{t('common.cancel')}</Button>
                    <Button variant="primary" onClick={merge} loading={busy} disabled={chosen.length === 0}>
                        <Combine size={13} /> {t('person.merge', { count: chosen.length || '' })}
                    </Button>
                </>
            )}
        >
            <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={t('person.findACard')}
                aria-label={t('person.findACard')}
                className="mb-2 w-full rounded-b2 border border-line bg-fill px-3 py-2 text-[13px] text-text outline-none placeholder:text-faint"
            />
            <div className="max-h-72 space-y-1 overflow-y-auto">
                {others.length === 0 && <p className="py-6 text-center text-[12px] text-faint">{t('person.noOtherCardMatches')}</p>}
                {others.map((p) => {
                    const on = chosen.includes(p.person_id);
                    return (
                        <button
                            key={p.person_id}
                            type="button"
                            onClick={() => toggle(p.person_id)}
                            aria-pressed={on}
                            className={`flex w-full items-center gap-2.5 rounded-b2 border px-2.5 py-2 text-left transition-colors ${on ? 'border-line-strong bg-fill-3' : 'border-line hover:bg-fill'}`}
                        >
                            <span className="grid h-7 w-7 shrink-0 place-items-center rounded-b1 font-display text-[12px] font-bold" style={{ background: 'var(--cognition-soft)', color: 'var(--cognition)' }}>
                                {initials(p.name)}
                            </span>
                            <span className="min-w-0 flex-1">
                                <span className="block truncate text-[12.5px] text-text">{p.name}</span>
                                <span className="block truncate font-mono text-[11px] text-faint">
                                    {[...(p.names || []).slice(1), ...platformsOf(p.identities).map(platformLabel)].join(' · ') || t('person.noAccount')} · {t('memoryPeople.facts', { count: p.facts.length })}
                                </span>
                            </span>
                            <span className={`h-4 w-4 shrink-0 rounded-full border ${on ? 'border-transparent' : 'border-line-strong'}`} style={on ? { background: 'var(--vital)' } : undefined} />
                        </button>
                    );
                })}
            </div>
        </Modal>
    );
}
