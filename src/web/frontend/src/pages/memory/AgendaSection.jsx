import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CalendarClock, Check, CheckCircle2, Repeat, RotateCcw } from 'lucide-react';
import { api, last } from '../../api';
import { dayAndTime } from '../../lib/format';
import { fromLocalInput, fromNow, REPEATS, repeatLabel, toLocalInput } from '../../lib/memory';
import { useToast } from '../../state/ToastProvider';
import { Button } from '../../components/ui/controls';
import { Badge } from '../../components/ui/feedback';
import { Select, TextInput } from '../../components/ui/fields';
import EventsPanel from './EventsPanel';
import OpenMatters from './OpenMatters';
import { EditableRow, Panel, SectionSkeleton } from './parts';
import { t } from '../../i18n/index.js';

/**
 * What she means to do later: "ask Marco tomorrow how the exam went". She
 * writes these herself; here they can be read, moved, closed or added.
 */
export default function AgendaSection({ onChanged, personId, personName, compact = false }) {
    const [agenda, setAgenda] = useState(() => last(() => api.agenda()) ?? null);
    const [people, setPeople] = useState(() => last(() => api.people()) ?? []);
    const [showDone, setShowDone] = useState(false);
    const toast = useToast();

    const load = useCallback(() => api.agenda().then(setAgenda).catch((e) => {
        setAgenda((was) => was ?? { pending: [], done: [] });
        toast.error(t('memoryAgenda.couldNotReadHerIntentions'), e.message);
    }), [toast]);

    useEffect(() => {
        load();
        if (!personId) api.people().then(setPeople).catch(() => {});
    }, [load, personId]);

    const apply = (promise) => promise.then((next) => { setAgenda(next); onChanged?.(); });

    if (agenda === null) return <SectionSkeleton />;

    const mine = (list) => (personId ? list.filter((i) => i.person_id === personId) : list);
    const pending = mine(agenda.pending);
    const done = mine(agenda.done);

    return (
        <div className={compact ? 'space-y-2.5' : 'mx-auto w-full max-w-3xl space-y-2.5'}>
            <EventsPanel personId={personId} personName={personName} onChanged={onChanged} />
            {!personId && <OpenMatters />}
            <Panel
                icon={CalendarClock}
                tone="var(--vital)"
                title={t('memoryAgenda.sheMeansTo')}
                hint={t('memoryAgenda.shePicksEachOneUp')}
                count={pending.length}
                bodyClassName="space-y-1"
            >
                {pending.length === 0 && <p className="py-4 text-center text-[12px] text-faint">{t('memoryAgenda.nothingPlanned')}</p>}
                {pending.map((item) => (
                    <AgendaRow key={item.id} item={item} apply={apply} showPerson={!personId} />
                ))}
                <AgendaAdd people={people} personId={personId} onAdd={(item) => apply(api.addAgenda(item))} />
            </Panel>

            {done.length > 0 && (
                <div className="text-center">
                    <Button size="sm" variant="ghost" onClick={() => setShowDone(!showDone)}>
                        {showDone ? t('common.hide') : t('common.show')} {t('memoryAgenda.doneOrDropped', { count: done.length })}
                    </Button>
                </div>
            )}
            {showDone && (
                <Panel icon={CheckCircle2} title={t('memoryAgenda.doneOrDropped2')} bodyClassName="space-y-1">
                    {done.map((item) => (
                        <AgendaRow key={item.id} item={item} apply={apply} showPerson={!personId} />
                    ))}
                </Panel>
            )}
        </div>
    );
}

function AgendaRow({ item, apply, showPerson }) {
    const [moving, setMoving] = useState(false);
    const [now] = useState(() => Date.now());
    const overdue = !item.done && item.due_ts * 1000 < now;
    return (
        <EditableRow
            text={item.note}
            onSave={(note) => apply(api.updateAgenda(item.id, { note }))}
            onDelete={() => apply(api.deleteAgenda(item.id))}
            className={item.done ? 'opacity-60' : undefined}
            meta={(
                <>
                    {moving ? (
                        <input
                            type="datetime-local"
                            defaultValue={toLocalInput(item.due_ts)}
                            autoFocus
                            onBlur={() => setMoving(false)}
                            onChange={(e) => {
                                const at = fromLocalInput(e.target.value);
                                if (at) apply(api.updateAgenda(item.id, { due_ts: at }));
                            }}
                            className="rounded-b1 border border-line bg-fill px-1.5 py-0.5 font-mono text-[11px] text-text"
                        />
                    ) : (
                        <button type="button" onClick={() => setMoving(true)} className="hover:text-text" title={t('memoryAgenda.moveIt')}>
                            {item.done ? t('memoryAgenda.wasDue') : t('memoryAgenda.due')} {fromNow(item.due_ts)} · {dayAndTime(item.due_ts)}
                        </button>
                    )}
                    {item.repeat && (
                        <span className="inline-flex items-center gap-1">
                            <Repeat size={9} /> {repeatLabel(item.repeat)}
                        </span>
                    )}
                    {overdue && <Badge color="var(--flux-err)">{t('memoryAgenda.overdue')}</Badge>}
                    {showPerson && item.person && (
                        <Link to={`/dashboard/memory/people/${encodeURIComponent(item.person_id)}`} className="underline-offset-2 hover:text-text hover:underline">
                            {t('memoryAgenda.with', { person: item.person })}
                        </Link>
                    )}
                    {item.conversation_key && item.conversation_key !== 'stage' && <span>{t('memoryAgenda.in', { conversation_key: item.conversation_key })}</span>}
                    <button
                        type="button"
                        onClick={() => apply(api.updateAgenda(item.id, { done: !item.done }))}
                        className="inline-flex items-center gap-1 rounded-full border border-line px-1.5 py-px hover:border-line-strong hover:text-text"
                    >
                        {item.done ? <><RotateCcw size={9} /> {t('memoryAgenda.reopen')}</> : <><Check size={9} /> {t('memoryAgenda.markDone')}</>}
                    </button>
                </>
            )}
        />
    );
}

function AgendaAdd({ people, personId, onAdd }) {
    const [note, setNote] = useState('');
    const [when, setWhen] = useState(() => toLocalInput(Date.now() / 1000 + 86400));
    const [who, setWho] = useState('');
    const [repeat, setRepeat] = useState('');
    const toast = useToast();

    const submit = async (e) => {
        e.preventDefault();
        const due = fromLocalInput(when);
        if (!note.trim() || !due) return;
        try {
            await onAdd({ note: note.trim(), due_ts: due, person_id: personId || who, repeat });
            setNote('');
        } catch (err) {
            toast.error(t('common.couldNotAddIt'), err.message);
        }
    };

    return (
        <form onSubmit={submit} className="flex flex-wrap gap-1.5 pt-2">
            <div className="min-w-[14rem] flex-1 basis-full sm:basis-0">
                <TextInput value={note} onChange={(e) => setNote(e.target.value)} placeholder={t('memoryAgenda.somethingSheShouldDoLater')} className="h-8 py-0! text-[12px]" />
            </div>
            <input
                type="datetime-local"
                value={when}
                onChange={(e) => setWhen(e.target.value)}
                aria-label={t('memoryAgenda.when')}
                className="h-8 rounded-b2 border border-line bg-fill px-2 text-[12px] text-text"
            />
            <div className="w-32 shrink-0">
                <Select value={repeat} onChange={(e) => setRepeat(e.target.value)} className="h-8 py-0! text-[12px]" aria-label={t('memoryAgenda.howOften')}>
                    {REPEATS.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
                </Select>
            </div>
            {!personId && people.length > 0 && (
                <div className="w-36 shrink-0">
                    <Select value={who} onChange={(e) => setWho(e.target.value)} className="h-8 py-0! text-[12px]" aria-label={t('memoryAgenda.withWhom')}>
                        <option value="">{t('memoryAgenda.withNobody')}</option>
                        {people.map((p) => <option key={p.person_id} value={p.person_id}>{p.name}</option>)}
                    </Select>
                </div>
            )}
            <Button size="sm" variant="outline" type="submit" disabled={!note.trim()}>{t('common.add')}</Button>
        </form>
    );
}
