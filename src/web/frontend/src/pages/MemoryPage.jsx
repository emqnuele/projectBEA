import React, { useCallback, useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { motion } from 'framer-motion';
import {
    BookOpen, Brain, CalendarClock, Save, Search, Sparkles, User, Users,
} from 'lucide-react';
import { api, last } from '../api';
import { compact } from '../lib/format';
import { cn } from '../lib/cn';
import { page } from '../lib/page';
import { SETTLE } from '../lib/springs';
import { useToast } from '../state/ToastProvider';
import { Glass } from '../components/glass/Glass';
import { ScrollRow } from '../components/ui/ScrollRow';
import { Button } from '../components/ui/controls';
import PeopleSection from './memory/PeopleSection';
import { SectionSkeleton } from './memory/parts';
import { t } from '../i18n/index.js';

const RosterSection = page(() => import('./memory/RosterSection'), SectionSkeleton);
const NotebookSection = page(() => import('./memory/NotebookSection'), SectionSkeleton);
const RecallSection = page(() => import('./memory/RecallSection'), SectionSkeleton);
const HerselfSection = page(() => import('./memory/HerselfSection'), SectionSkeleton);
const AgendaSection = page(() => import('./memory/AgendaSection'), SectionSkeleton);
const MindSection = page(() => import('./memory/MindSection'), SectionSkeleton);

const LATE = [RosterSection, NotebookSection, RecallSection, HerselfSection, AgendaSection, MindSection];

/**
 * Everything she remembers, and the hand that corrects it.
 *
 * Seven sections, each a real URL (`/dashboard/memory/:section`): the people
 * she has cards for, everyone she has met, the notebook of everything written
 * down, recall, what she knows about herself, what is ahead, and what is
 * in her head right now. Every line she wrote can be edited or taken back.
 */
const SECTIONS = [
    { id: 'people', get label() { return t('common.people'); }, icon: User, count: (o) => o.people, get hint() { return t('memory.thePeopleSheKeepsA'); } },
    { id: 'roster', get label() { return t('memory.everyoneMet'); }, icon: Users, count: (o) => o.roster, get hint() { return t('memory.everyAccountThatEverSpoke'); } },
    { id: 'notebook', get label() { return t('memory.notebook'); }, icon: BookOpen, count: (o) => o.memories, get hint() { return t('memory.diaryPagesRecapsAndNotes'); } },
    { id: 'recall', get label() { return t('common.recall'); }, icon: Search, get hint() { return t('memory.searchHerMemoryTheWay'); } },
    { id: 'herself', get label() { return t('memory.herself'); }, icon: Sparkles, count: (o) => o.self_facts + o.hot_facts, get hint() { return t('memory.herSelfLoreHerProfile'); } },
    { id: 'agenda', get label() { return t('memory.comingUp'); }, icon: CalendarClock, count: (o) => o.agenda, get hint() { return t('memory.whatIsComingAndWhat'); } },
    { id: 'mind', get label() { return t('common.rightNow'); }, icon: Brain, get hint() { return t('memory.herWorkingMemoryTheLive'); } },
];

const planned = (agenda, events) => (agenda?.pending.length || 0) + (events?.ahead.length || 0);

export default function MemoryPage() {
    const { section: wanted } = useParams();
    const navigate = useNavigate();
    const section = SECTIONS.find((s) => s.id === wanted) || SECTIONS[0];
    const [overview, setOverview] = useState(() => {
        const counts = last(() => api.memoryOverview());
        const agenda = last(() => api.agenda());
        const events = last(() => api.memoryEvents());
        return counts && agenda && events ? { ...counts, agenda: planned(agenda, events) } : null;
    });
    const [saving, setSaving] = useState(false);
    const toast = useToast();

    const refresh = useCallback(async () => {
        const [o, a, e] = await Promise.allSettled([api.memoryOverview(), api.agenda(), api.memoryEvents()]);
        setOverview({
            ...(o.status === 'fulfilled' ? o.value : { people: 0, roster: 0, memories: 0, self_facts: 0, hot_facts: 0, rag_ready: false }),
            agenda: planned(a.value, e.value),
        });
    }, []);

    useEffect(() => { refresh(); }, [refresh]);
    // whoever opens one section goes through the others
    useEffect(() => { LATE.forEach((late) => late.preload()); }, []);

    const go = (id) => navigate(id === 'people' ? '/dashboard/memory' : `/dashboard/memory/${id}`);

    const saveNow = async () => {
        setSaving(true);
        try {
            const result = await api.saveMemory();
            if (result.status === 'success') {
                toast.success(t('memory.thisConversationWentIntoLong'));
                refresh();
            } else {
                toast.error(t('common.nothingWasSaved'), result.message);
            }
        } catch (e) {
            toast.error(t('common.nothingWasSaved'), e.message);
        } finally {
            setSaving(false);
        }
    };

    const Section = {
        people: PeopleSection, roster: RosterSection, notebook: NotebookSection, recall: RecallSection,
        herself: HerselfSection, agenda: AgendaSection, mind: MindSection,
    }[section.id];

    return (
        <div className="flex h-full min-h-0 flex-col gap-2.5">
            <Glass quiet className="rounded-b3">
                <div className="flex flex-wrap items-center gap-3 px-4 pb-2 pt-3.5">
                    <div className="mr-auto min-w-0">
                        <h1 className="font-display text-[15px] font-semibold text-text">{t('common.memory')}</h1>
                        <p className="text-[12px] text-faint">
                            {t('memory.everythingSheHasWrittenDown')}
                        </p>
                    </div>
                    <Button size="sm" variant="outline" onClick={saveNow} loading={saving} title={t('memory.writeTheCurrentConversation')}>
                        <Save size={13} /> {t('memory.saveThisChatNow')}
                    </Button>
                </div>

                <ScrollRow className="flex gap-1 px-2.5 pb-2.5 pt-1" aria-label={t('memory.memorySections')} current={section.id}>
                    {SECTIONS.map((s) => {
                        const active = s.id === section.id;
                        const count = overview && s.count ? s.count(overview) : null;
                        return (
                            <button
                                key={s.id}
                                type="button"
                                onClick={() => go(s.id)}
                                aria-current={active ? 'page' : undefined}
                                title={s.hint}
                                className={cn(
                                    'relative flex shrink-0 items-center gap-2 rounded-b2 px-3 py-2 text-[12px] font-semibold transition-colors',
                                    active ? 'text-text' : 'text-faint hover:bg-fill hover:text-dim',
                                )}
                            >
                                {active && (
                                    <motion.span
                                        layoutId="memory-section"
                                        className="absolute inset-0 rounded-b2 border border-line-strong bg-fill-3"
                                        transition={SETTLE}
                                    />
                                )}
                                <s.icon size={14} className="relative" />
                                <span className="relative">{s.label}</span>
                                {count !== null && (
                                    <span className="tnum relative rounded-full bg-fill-2 px-1.5 font-mono text-[11px] font-medium text-faint">
                                        {compact(count)}
                                    </span>
                                )}
                            </button>
                        );
                    })}
                </ScrollRow>
            </Glass>

            {overview && !overview.rag_ready && ['notebook', 'recall'].includes(section.id) && (
                <Glass quiet className="rounded-b3 px-4 py-3 text-[12px] text-dim">
                    {t('memory.longTermMemoryIsOff')}
                </Glass>
            )}

            <div className="min-h-0 flex-1 overflow-y-auto pr-0.5">
                <Section key={section.id} onChanged={refresh} />
            </div>
        </div>
    );
}
