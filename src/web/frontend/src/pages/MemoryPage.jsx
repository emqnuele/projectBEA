import React, { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { motion } from 'framer-motion';
import {
    BookOpen, Brain, CalendarClock, Save, Search, Sparkles, User, Users,
} from 'lucide-react';
import { api } from '../api';
import { compact } from '../lib/format';
import { cn } from '../lib/cn';
import { SETTLE } from '../lib/springs';
import { useToast } from '../state/ToastProvider';
import { Glass } from '../components/glass/Glass';
import { Button } from '../components/ui/controls';
import { SectionSkeleton } from './memory/parts';

const PeopleSection = lazy(() => import('./memory/PeopleSection'));
const RosterSection = lazy(() => import('./memory/RosterSection'));
const NotebookSection = lazy(() => import('./memory/NotebookSection'));
const RecallSection = lazy(() => import('./memory/RecallSection'));
const HerselfSection = lazy(() => import('./memory/HerselfSection'));
const AgendaSection = lazy(() => import('./memory/AgendaSection'));
const MindSection = lazy(() => import('./memory/MindSection'));

/**
 * Everything she remembers, and the hand that corrects it.
 *
 * Seven sections, each a real URL (`/dashboard/memory/:section`): the people
 * she has cards for, everyone she has met, the notebook of everything written
 * down, recall, what she knows about herself, what she means to do, and what is
 * in her head right now. Every line she wrote can be edited or taken back.
 */
const SECTIONS = [
    { id: 'people', label: 'People', icon: User, count: (o) => o.people, hint: 'The people she keeps a card for' },
    { id: 'roster', label: 'Everyone met', icon: Users, count: (o) => o.roster, hint: 'Every account that ever spoke to her' },
    { id: 'notebook', label: 'Notebook', icon: BookOpen, count: (o) => o.memories, hint: 'Diary pages, recaps and notes, line by line' },
    { id: 'recall', label: 'Recall', icon: Search, hint: 'Search her memory the way she does' },
    { id: 'herself', label: 'Herself', icon: Sparkles, count: (o) => o.self_facts + o.hot_facts, hint: 'Her self-lore, her profile, what is true right now' },
    { id: 'agenda', label: 'Intentions', icon: CalendarClock, count: (o) => o.agenda, hint: 'What she means to do later' },
    { id: 'mind', label: 'Right now', icon: Brain, hint: 'Her working memory: the live context window' },
];

export default function MemoryPage() {
    const { section: wanted } = useParams();
    const navigate = useNavigate();
    const section = SECTIONS.find((s) => s.id === wanted) || SECTIONS[0];
    const [overview, setOverview] = useState(null);
    const [saving, setSaving] = useState(false);
    const toast = useToast();

    const refresh = useCallback(async () => {
        const [o, a] = await Promise.allSettled([api.memoryOverview(), api.agenda()]);
        setOverview({
            ...(o.status === 'fulfilled' ? o.value : { people: 0, roster: 0, memories: 0, self_facts: 0, hot_facts: 0, rag_ready: false }),
            agenda: a.status === 'fulfilled' ? a.value.pending.length : 0,
        });
    }, []);

    useEffect(() => { refresh(); }, [refresh]);

    const go = (id) => navigate(id === 'people' ? '/dashboard/memory' : `/dashboard/memory/${id}`);

    const saveNow = async () => {
        setSaving(true);
        try {
            const result = await api.saveMemory();
            if (result.status === 'success') {
                toast.success('This conversation went into long-term memory');
                refresh();
            } else {
                toast.error('Nothing was saved', result.message);
            }
        } catch (e) {
            toast.error('Nothing was saved', e.message);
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
                        <h1 className="font-display text-[15px] font-semibold text-text">Memory</h1>
                        <p className="text-[11.5px] text-faint">
                            Everything she has written down. Click any line to correct it; nothing here is read-only.
                        </p>
                    </div>
                    <Button size="sm" variant="outline" onClick={saveNow} loading={saving} title="Write the current conversation to long-term memory now, without waiting for her to sleep">
                        <Save size={13} /> Save this chat now
                    </Button>
                </div>

                <nav className="flex gap-1 overflow-x-auto px-2.5 pb-2.5 pt-1" aria-label="Memory sections">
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
                                    <span className="tnum relative rounded-full bg-fill-2 px-1.5 font-mono text-[10px] font-medium text-faint">
                                        {compact(count)}
                                    </span>
                                )}
                            </button>
                        );
                    })}
                </nav>
            </Glass>

            {overview && !overview.rag_ready && ['notebook', 'recall'].includes(section.id) && (
                <Glass quiet className="rounded-b3 px-4 py-3 text-[12px] text-dim">
                    Long-term memory is off. Turn on the memory ability in Skills to let her keep and search a notebook.
                </Glass>
            )}

            <div className="min-h-0 flex-1 overflow-y-auto pr-0.5">
                <Suspense fallback={<SectionSkeleton />}>
                    <Section onChanged={refresh} />
                </Suspense>
            </div>
        </div>
    );
}
