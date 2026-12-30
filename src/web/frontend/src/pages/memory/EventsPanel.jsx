import React, { useCallback, useEffect, useState } from 'react';
import { CalendarHeart, CalendarPlus, Check, MapPin, Pencil, Repeat, RotateCcw, Trash2, Users, X } from 'lucide-react';
import { api, last } from '../../api';
import { cn } from '../../lib/cn';
import { closed, eventsOf, fromForm, toForm, whenText } from '../../lib/events';
import { fromNow } from '../../lib/memory';
import { useDialog } from '../../state/DialogProvider';
import { useToast } from '../../state/ToastProvider';
import { Button, IconButton } from '../../components/ui/controls';
import { Badge } from '../../components/ui/feedback';
import { TextInput } from '../../components/ui/fields';
import { Panel } from './parts';
import { t } from '../../i18n/index.js';

const NONE = { ahead: [], over: [], past: [] };

/**
 * What is going to happen and what has been: an exam, a trip, a birthday.
 *
 * She writes these down as people tell her and asks how they went; here they
 * can be added, moved, closed with how it went, or taken out.
 */
export default function EventsPanel({ personId, personName = '', onChanged }) {
    const [events, setEvents] = useState(() => last(() => api.memoryEvents()) ?? null);
    const [adding, setAdding] = useState(false);
    const [showPast, setShowPast] = useState(false);
    const toast = useToast();

    useEffect(() => {
        api.memoryEvents().then(setEvents).catch((e) => {
            setEvents((was) => was ?? NONE);
            toast.error(t('memoryEvents.couldNotRead'), e.message);
        });
    }, [toast]);

    const apply = useCallback(async (promise) => {
        try {
            setEvents(await promise);
            onChanged?.();
            return true;
        } catch (e) {
            toast.error(t('memoryEvents.couldNotSave'), e.message);
            return false;
        }
    }, [toast, onChanged]);

    const { ahead, over, past } = eventsOf(events ?? NONE, personId);
    const rows = (list) => list.map((event) => <EventRow key={event.id} event={event} apply={apply} />);

    return (
        <Panel
            icon={CalendarHeart}
            tone="var(--cognition)"
            title={t('memoryEvents.whatIsComingUp')}
            hint={t('memoryEvents.sheWritesThemDown')}
            count={events ? ahead.length : undefined}
            action={!adding && (
                <Button size="sm" variant="outline" onClick={() => setAdding(true)}>
                    <CalendarPlus size={12} /> {t('common.add')}
                </Button>
            )}
            bodyClassName="space-y-1"
        >
            {adding && (
                <EventForm
                    who={personName}
                    onCancel={() => setAdding(false)}
                    onSave={async (body) => { if (await apply(api.addEvent(body))) setAdding(false); }}
                />
            )}
            {events && !adding && ahead.length + over.length === 0 && (
                <p className="py-4 text-center text-[12px] text-faint">{t('memoryEvents.nothingComing')}</p>
            )}
            {over.length > 0 && (
                <>
                    <h3 className="px-2.5 pt-1 eyebrow text-faint">{t('memoryEvents.howDidItGo')}</h3>
                    {rows(over)}
                    {ahead.length > 0 && <h3 className="px-2.5 pt-2 eyebrow text-faint">{t('memoryEvents.ahead')}</h3>}
                </>
            )}
            {rows(ahead)}
            {past.length > 0 && (
                <div className="pt-1 text-center">
                    <Button size="sm" variant="ghost" onClick={() => setShowPast(!showPast)} aria-expanded={showPast}>
                        {showPast ? t('common.hide') : t('common.show')} {t('memoryEvents.alreadyBeen', { count: past.length })}
                    </Button>
                </div>
            )}
            {showPast && rows(past)}
        </Panel>
    );
}

function EventRow({ event, apply }) {
    const [mode, setMode] = useState('');
    const [busy, setBusy] = useState(false);
    const dialog = useDialog();
    const when = whenText(event);
    const planned = event.status === 'planned';

    const run = async (promise) => {
        setBusy(true);
        const ok = await apply(promise);
        setBusy(false);
        if (ok) setMode('');
        return ok;
    };
    const remove = async () => {
        const ok = await dialog.confirm({
            danger: true, confirmLabel: t('memoryParts.delete'),
            title: t('memoryEvents.deleteIt', { what: event.what }), message: t('memoryEvents.sheWillNotKnow'),
        });
        if (ok) run(api.deleteEvent(event.id));
    };

    if (mode === 'edit') {
        return (
            <EventForm event={event} onCancel={() => setMode('')} onSave={(body) => run(api.updateEvent(event.id, body))} />
        );
    }

    return (
        <div className={cn('group rounded-b2 border border-transparent px-2.5 py-2 transition-colors hover:border-line hover:bg-fill', busy && 'opacity-50')}>
            <div className="flex items-start gap-3">
                <div className="min-w-0 flex-1">
                    <p className="text-[13px] leading-snug text-text">{event.what}</p>
                    <p className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[12px] text-faint">
                        <span className="text-dim">{when || t('memoryEvents.noDayYet')}</span>
                        {event.starts_at > 0 && planned && <span>{fromNow(event.starts_at)}</span>}
                        {event.people.length > 0 && <span className="inline-flex items-center gap-1"><Users size={10} /> {event.people.join(', ')}</span>}
                        {event.place && <span className="inline-flex items-center gap-1"><MapPin size={10} /> {event.place}</span>}
                        {event.every_year && <span className="inline-flex items-center gap-1"><Repeat size={10} /> {t('memoryEvents.everyYear')}</span>}
                        {event.status === 'called_off' && <Badge color="var(--flux-err)">{t('memoryEvents.calledOff')}</Badge>}
                    </p>
                    {event.outcome && <p className="mt-1 text-[12.5px] leading-snug text-dim">{event.outcome}</p>}
                </div>
                <div className="flex shrink-0 gap-0.5 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100 [@media(hover:none)]:opacity-100">
                    {planned
                        ? <IconButton size="sm" label={t('memoryEvents.itHasBeen')} onClick={() => setMode('close')}><Check size={12} /></IconButton>
                        : <IconButton size="sm" label={t('memoryEvents.stillToCome')} onClick={() => run(api.updateEvent(event.id, closed(event, 'planned')))}><RotateCcw size={12} /></IconButton>}
                    <IconButton size="sm" label={t('memoryParts.edit')} onClick={() => setMode('edit')}><Pencil size={12} /></IconButton>
                    <IconButton size="sm" label={t('memoryParts.delete')} onClick={remove} className="hover:text-[color:var(--flux-err)]"><Trash2 size={12} /></IconButton>
                </div>
            </div>
            {mode === 'close' && (
                <Ending onCancel={() => setMode('')} onClose={(status, outcome) => run(api.updateEvent(event.id, closed(event, status, outcome)))} />
            )}
        </div>
    );
}

/** How it went, and whether it went at all. */
function Ending({ onClose, onCancel }) {
    const [outcome, setOutcome] = useState('');
    return (
        <form onSubmit={(e) => { e.preventDefault(); onClose('done', outcome.trim()); }} className="mt-2 flex flex-wrap items-center gap-1.5">
            <div className="min-w-[12rem] flex-1">
                <TextInput
                    autoFocus value={outcome} maxLength={1000}
                    onChange={(e) => setOutcome(e.target.value)}
                    placeholder={t('memoryEvents.howItWent')} aria-label={t('memoryEvents.howItWent')}
                    className="h-8 py-0! text-[12px]"
                />
            </div>
            <Button size="sm" variant="primary" type="submit"><Check size={12} /> {t('memoryEvents.itHasBeen')}</Button>
            <Button size="sm" variant="outline" onClick={() => onClose('called_off', outcome.trim())}>{t('memoryEvents.calledOff')}</Button>
            <IconButton size="sm" label={t('common.cancel')} onClick={onCancel}><X size={12} /></IconButton>
        </form>
    );
}

function EventForm({ event = null, who = '', onSave, onCancel }) {
    const [form, setForm] = useState(() => ({ ...toForm(event), ...(event ? {} : { who }) }));
    const [busy, setBusy] = useState(false);
    const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));

    const submit = async (e) => {
        e.preventDefault();
        if (!form.what.trim() || busy) return;
        setBusy(true);
        await onSave(fromForm(form, event));
        setBusy(false);
    };
    const input = (key, label, props = {}) => (
        <label className={cn('block min-w-0', props.wide)}>
            <span className="mb-1 block text-[12px] text-faint">{label}</span>
            <TextInput value={form[key]} onChange={set(key)} type={props.type} min={props.min} disabled={props.disabled} maxLength={props.max} autoFocus={props.autoFocus} className="h-8 py-0! text-[12px]" />
        </label>
    );

    return (
        <form onSubmit={submit} className="@container rounded-b2 border border-line-strong bg-fill-2 p-3">
            <div className="grid gap-2.5 @md:grid-cols-6">
                {input('what', t('memoryEvents.what'), { wide: '@md:col-span-6', max: 200, autoFocus: true })}
                {input('day', t('memoryEvents.day'), { type: 'date', wide: '@md:col-span-2' })}
                {input('time', t('memoryEvents.time'), { type: 'time', wide: '@md:col-span-2', disabled: !form.day })}
                {input('until', t('memoryEvents.until'), { type: 'date', wide: '@md:col-span-2', min: form.day || undefined, disabled: !form.day || Boolean(form.time) })}
                {input('who', t('memoryEvents.who'), { wide: '@md:col-span-3' })}
                {input('place', t('memoryEvents.place'), { wide: '@md:col-span-3', max: 120 })}
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-1.5">
                <label className="mr-auto inline-flex items-center gap-2 text-[12px] text-dim">
                    <input
                        type="checkbox" checked={form.yearly} disabled={!form.day}
                        onChange={(e) => setForm((f) => ({ ...f, yearly: e.target.checked }))}
                    />
                    {t('memoryEvents.everyYear')}
                </label>
                <Button size="sm" variant="ghost" onClick={onCancel}>{t('common.cancel')}</Button>
                <Button size="sm" variant="primary" type="submit" loading={busy} disabled={!form.what.trim()}>{t('common.save')}</Button>
            </div>
        </form>
    );
}
