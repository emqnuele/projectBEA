import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AnimatePresence, Reorder, useDragControls } from 'framer-motion';
import { Ban, Check, GripVertical, Megaphone, Play, Plus, RotateCcw, Trash2, Undo2 } from 'lucide-react';
import { api, last } from '../api';
import { relativeTime } from '../lib/format';
import { pollWhileVisible } from '../lib/poll';
import { cn } from '../lib/cn';
import { useToast } from '../state/ToastProvider';
import { useDialog } from '../state/DialogProvider';
import { Glass } from '../components/glass/Glass';
import { Button, IconButton } from '../components/ui/controls';
import { EmptyState, Skeleton } from '../components/ui/feedback';
import { ProgressRing } from '../components/motion/effects';
import { t } from '../i18n/index.js';

const STATUS = {
    todo: { get label() { return t('plan.toDo'); }, color: 'var(--text-faint)' },
    doing: { get label() { return t('plan.doing'); }, color: 'var(--vital)' },
    done: { get label() { return t('plan.done'); }, color: 'var(--flux-act)' },
    dropped: { get label() { return t('plan.dropped'); }, color: 'var(--flux-mute)' },
};

export default function PlanPage() {
    const [plan, setPlan] = useState(() => last(() => api.plan()) ?? null);
    const [directive, setDirective] = useState(plan?.directive || '');
    const [newObjective, setNewObjective] = useState('');
    const [order, setOrder] = useState(plan?.objectives || []);
    const [savingDirective, setSavingDirective] = useState(false);
    const [inGame, setInGame] = useState(() => Boolean(last(() => api.skills())?.minecraft?.active));
    const [asking, setAsking] = useState(false);

    const dirty = useRef(false);
    const toast = useToast();
    const dialog = useDialog();

    const apply = useCallback((data) => {
        setPlan(data);
        setOrder(data.objectives || []);
        if (!dirty.current) setDirective(data.directive || '');
    }, []);

    const load = useCallback(async () => {
        try {
            apply(await api.plan());
        } catch (e) {
            setPlan((was) => was ?? { directive: '', objectives: [] });
            toast.error(t('plan.couldNotLoadThePlan'), e.message);
        }
        // asking what she is doing only means anything while she has a body in there
        try {
            setInGame(Boolean((await api.skills())?.minecraft?.active));
        } catch {
            setInGame(false);
        }
    }, [apply, toast]);

    // she closes objectives herself while the stream runs, so this stays a poll
    useEffect(() => {
        load();
        return pollWhileVisible(load, 5000);
    }, [load]);

    const call = async (promise, failure) => {
        try {
            apply(await promise);
            return true;
        } catch (e) {
            toast.error(failure, e.message);
            return false;
        }
    };

    const saveDirective = async () => {
        if (!dirty.current) return;
        setSavingDirective(true);
        const ok = await call(api.setDirective(directive), t('plan.theOrdersWereNotSaved'));
        setSavingDirective(false);
        // only forget the local edit once the server has it
        if (ok) { dirty.current = false; toast.success(t('plan.ordersSaved')); }
    };

    const askWhatSheIsDoing = async () => {
        setAsking(true);
        try {
            await api.askMinecraft();
            toast.success(t('plan.askedHer'));
        } catch (e) {
            toast.error(t('plan.sheDidNotHearThat'), e.message);
        }
        setAsking(false);
    };

    const addObjective = async () => {
        const text = newObjective.trim();
        if (!text) return;
        setNewObjective('');
        await call(api.addObjective(text), t('plan.theObjectiveWasNotAdded'));
    };

    const setStatus = (id, status) =>
        call(api.updateObjective(id, { status }), t('plan.thatObjectiveDidNotChange'));

    const editText = (id, text) =>
        call(api.updateObjective(id, { text }), t('plan.theWordingDidNotSave'));

    const remove = async (objective) => {
        const ok = await dialog.confirm({
            title: t('plan.removeThisObjective'),
            message: objective.text,
            confirmLabel: t('plan.remove'),
            danger: true,
        });
        if (ok) await call(api.deleteObjective(objective.id), t('plan.itCouldNotBeRemoved'));
    };

    const commitOrder = async (next) => {
        setOrder(next);
        await call(api.reorderPlan(next.map((o) => o.id)), t('plan.theNewOrderDidNot'));
    };

    const clearPlan = async () => {
        const ok = await dialog.confirm({
            title: t('plan.clearToday'),
            message: t('plan.theOrdersAndEveryObjective'),
            confirmLabel: t('plan.clearIt'),
            danger: true,
        });
        if (!ok) return;
        dirty.current = false;
        setDirective('');
        if (await call(api.resetPlan(), t('plan.thePlanWasNotCleared'))) toast.success(t('plan.planCleared'));
    };

    if (plan === null) {
        return (
            <div className="mx-auto w-full max-w-3xl space-y-3">
                <Skeleton className="h-28" />
                <Skeleton className="h-64" />
            </div>
        );
    }

    const objectives = order;
    const closed = objectives.filter((o) => o.status === 'done' || o.status === 'dropped').length;
    const progress = objectives.length ? closed / objectives.length : 0;

    return (
        <div className="h-full overflow-y-auto">
            <div className="mx-auto w-full max-w-3xl space-y-2.5 pb-6">

                <Glass className="rounded-b3 p-5 sm:p-6">
                    <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-2">
                        <span className="eyebrow text-faint">
                            {t('plan.todayInHerOwnContext')}
                        </span>
                        {savingDirective && <span className="text-[11px] text-faint">{t('plan.saving')}</span>}
                        <span className="ml-auto flex items-center gap-3">
                            {inGame && (
                                <Button size="sm" onClick={askWhatSheIsDoing} loading={asking}>
                                    <Megaphone size={13} /> {t('plan.whatAreYouDoing')}
                                </Button>
                            )}
                            {objectives.length > 0 && (
                                <ProgressRing value={progress} size={30} thickness={2.5} />
                            )}
                            <span className="tnum whitespace-nowrap font-mono text-[12px] text-faint">
                                {t('plan.closed', { closed, count: objectives.length })}
                            </span>
                        </span>
                    </div>

                    <textarea
                        value={directive}
                        onChange={(e) => { dirty.current = true; setDirective(e.target.value); }}
                        onBlur={saveDirective}
                        rows={2}
                        placeholder={t('plan.whatIsTodayAbout')}
                        aria-label={t('plan.todaysOrders')}
                        className="bare field-sizing-content w-full resize-none bg-transparent font-display text-[22px] font-bold leading-snug
                                   tracking-tight text-text outline-none placeholder:text-faint sm:text-3xl"
                    />
                    <p className="mt-2 text-[12px] text-faint">
                        {t('plan.sheReadsThisEverySingle')}
                    </p>
                </Glass>

                <Glass quiet className="rounded-b3 p-4 sm:p-5">
                    <div className="mb-3 flex items-center gap-3">
                        <h2 className="font-display text-[13px] font-semibold text-text">{t('plan.objectives')}</h2>
                        <span className="h-px flex-1 bg-[color:var(--line)]" />
                        {(objectives.length > 0 || plan.directive) && (
                            <button
                                onClick={clearPlan}
                                className="flex items-center gap-1.5 text-[12px] text-faint transition-colors hover:text-text"
                            >
                                <RotateCcw size={11} /> {t('plan.clearToday')}
                            </button>
                        )}
                    </div>

                    {objectives.length === 0 ? (
                        <EmptyState icon={Check} title={t('plan.nothingOnTheList')}>
                            {t('plan.sheWillStillReactTo')}
                        </EmptyState>
                    ) : (
                        <Reorder.Group axis="y" values={objectives} onReorder={commitOrder} className="space-y-1">
                            <AnimatePresence initial={false}>
                                {objectives.map((objective) => (
                                    <ObjectiveRow
                                        key={objective.id}
                                        objective={objective}
                                        onStatus={setStatus}
                                        onEdit={editText}
                                        onRemove={remove}
                                    />
                                ))}
                            </AnimatePresence>
                        </Reorder.Group>
                    )}

                    <div className="mt-4 flex gap-2">
                        <input
                            value={newObjective}
                            onChange={(e) => setNewObjective(e.target.value)}
                            onKeyDown={(e) => e.key === 'Enter' && addObjective()}
                            placeholder={t('plan.buildABaseBeforeDark')}
                            aria-label={t('plan.newObjective')}
                            className="min-w-0 flex-1 rounded-b2 border border-line bg-fill px-3 py-2
                                       text-[13px] text-text outline-none transition-colors
                                       placeholder:text-faint"
                        />
                        <Button variant="primary" onClick={addObjective} disabled={!newObjective.trim()}>
                            <Plus size={14} /> {t('common.add')}
                        </Button>
                    </div>
                </Glass>
            </div>
        </div>
    );
}

function ObjectiveRow({ objective, onStatus, onEdit, onRemove }) {
    const [editing, setEditing] = useState(false);
    const [draft, setDraft] = useState(objective.text);
    const controls = useDragControls();
    const status = STATUS[objective.status] || STATUS.todo;
    const closed = objective.status === 'done' || objective.status === 'dropped';

    const commit = () => {
        setEditing(false);
        const text = draft.trim();
        if (text && text !== objective.text) onEdit(objective.id, text);
        else setDraft(objective.text);
    };

    return (
        <Reorder.Item
            value={objective}
            dragListener={false}
            dragControls={controls}
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, height: 0 }}
            className="group flex flex-wrap items-start gap-x-2.5 gap-y-1 rounded-b2 border border-transparent px-2 py-2
                       transition-colors hover:border-line hover:bg-fill"
        >
            <button
                onPointerDown={(e) => controls.start(e)}
                aria-label={t('plan.reorder')}
                className="mt-0.5 cursor-grab touch-none text-faint opacity-0 transition-opacity
                           focus-visible:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100 active:cursor-grabbing"
            >
                <GripVertical size={13} />
            </button>

            <span
                className={cn(
                    'mt-0.5 w-[3px] self-stretch rounded-full',
                    objective.status === 'doing' && 'animate-[bea-pulse_1.8s_ease-in-out_infinite]',
                )}
                style={{ background: status.color }}
            />

            <div className="min-w-0 flex-[1_1_0%]">
                {editing ? (
                    <input
                        autoFocus
                        value={draft}
                        onChange={(e) => setDraft(e.target.value)}
                        onBlur={commit}
                        onKeyDown={(e) => {
                            if (e.key === 'Enter') commit();
                            if (e.key === 'Escape') { setDraft(objective.text); setEditing(false); }
                        }}
                        className="w-full rounded-b1 border border-line-strong bg-fill-2 px-2 py-1 text-[13px] text-text outline-none"
                    />
                ) : (
                    <button
                        onClick={() => setEditing(true)}
                        className={cn(
                            'block w-full text-left text-[13px] leading-snug',
                            closed ? 'text-faint line-through' : 'text-text',
                        )}
                    >
                        {objective.text}
                    </button>
                )}
                {objective.detail && <p className="mt-0.5 text-[12px] text-faint">{objective.detail}</p>}
                {closed && objective.updated_at && (
                    <p className="mt-0.5 font-mono text-[11px] text-faint">
                        {status.label.toLowerCase()} {relativeTime(objective.updated_at)}
                    </p>
                )}
                {objective.outcome && (
                    <p className="mt-1 text-[12px] italic text-dim">“{objective.outcome}”</p>
                )}
            </div>

            <span
                className="eyebrow mt-0.5 shrink-0"
                style={{ color: status.color }}
            >
                {status.label}
            </span>

            <span className="flex shrink-0 items-center gap-0.5 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100 max-sm:ml-auto max-sm:basis-full max-sm:justify-end pointer-coarse:opacity-100">
                {objective.status === 'todo' && (
                    <IconButton label={t('plan.startIt')} size="sm" className="pointer-coarse:h-10 pointer-coarse:w-10" onClick={() => onStatus(objective.id, 'doing')}>
                        <Play size={12} />
                    </IconButton>
                )}
                {objective.status !== 'done' && (
                    <IconButton label={t('plan.markDone')} size="sm" className="pointer-coarse:h-10 pointer-coarse:w-10" onClick={() => onStatus(objective.id, 'done')}>
                        <Check size={12} />
                    </IconButton>
                )}
                {closed ? (
                    <IconButton label={t('plan.reopen')} size="sm" className="pointer-coarse:h-10 pointer-coarse:w-10" onClick={() => onStatus(objective.id, 'todo')}>
                        <Undo2 size={12} />
                    </IconButton>
                ) : (
                    <IconButton label={t('plan.dropIt')} size="sm" className="pointer-coarse:h-10 pointer-coarse:w-10" onClick={() => onStatus(objective.id, 'dropped')}>
                        <Ban size={12} />
                    </IconButton>
                )}
                <IconButton label={t('plan.remove')} size="sm" className="pointer-coarse:h-10 pointer-coarse:w-10" onClick={() => onRemove(objective)}>
                    <Trash2 size={12} />
                </IconButton>
            </span>
        </Reorder.Item>
    );
}
