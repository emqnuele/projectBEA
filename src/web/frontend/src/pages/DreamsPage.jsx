import React, { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Moon } from 'lucide-react';
import { api } from '../api';
import { cn } from '../lib/cn';
import { dayAndTime } from '../lib/format';
import { kept, markRead, titleOf } from '../lib/dreams';
import { useDream, useDreamList } from '../hooks/useDreams';
import { useBrain } from '../state/BrainProvider';
import { useToast } from '../state/ToastProvider';
import { DreamReport } from '../components/dreams/DreamReport';
import { MoonPhase } from '../components/dreams/MoonPhase';
import { Glass } from '../components/glass/Glass';
import { Button } from '../components/ui/controls';
import { EmptyState, Skeleton } from '../components/ui/feedback';
import { t } from '../i18n/index.js';

const PAGE = 30;

/** What she did while she slept, and what she made of it. */
export default function DreamsPage() {
    const { dreamId } = useParams();
    const { data: newest, error } = useDreamList();
    const [older, setOlder] = useState([]);
    const [more, setMore] = useState(true);
    const toast = useToast();

    if (!newest) {
        return error
            ? <Glass quiet className="rounded-b3"><EmptyState icon={Moon} title={t('dreams.couldNotReadHerDreams')}>{error}</EmptyState></Glass>
            : <div className="grid gap-2.5 lg:grid-cols-[17rem_1fr]"><Skeleton className="h-64" /><Skeleton className="h-96" /></div>;
    }

    if (newest.length === 0) {
        return (
            <Glass quiet className="rounded-b3">
                <EmptyState icon={Moon} title={t('dreams.sheHasNotDreamtYet')} action={<SleepButton />}>
                    {t('dreams.whenSheSleepsSheGoes')}
                </EmptyState>
            </Glass>
        );
    }

    // a dream that has just ended pushes the last of the newest into the older ones
    const seen = new Set(newest.map((d) => d.id));
    const dreams = [...newest, ...older.filter((d) => !seen.has(d.id))];
    const id = Number(dreamId) || dreams[0].id;

    const loadOlder = async () => {
        try {
            const { dreams: page } = await api.dreams({ limit: PAGE, before: dreams.at(-1).id });
            setOlder((was) => [...was, ...page]);
            setMore(page.length === PAGE);
        } catch (e) {
            toast.error(t('dreams.couldNotReadTheOlder'), e.message);
        }
    };

    return (
        <div className="flex h-full flex-col gap-2.5 overflow-y-auto lg:flex-row lg:overflow-hidden">
            <Glass quiet className="flex shrink-0 flex-col rounded-b3 p-2 lg:w-[17rem]">
                <nav aria-label={t('dreams.dreams')} className="max-h-52 overflow-y-auto lg:max-h-none lg:flex-1">
                    {dreams.map((dream) => (
                        <Link
                            key={dream.id}
                            to={`/dashboard/dreams/${dream.id}`}
                            aria-current={dream.id === id ? 'page' : undefined}
                            className={cn(
                                'flex items-center gap-3 rounded-b2 px-2.5 py-2 transition-colors',
                                dream.id === id ? 'bg-fill-3' : 'hover:bg-fill-2',
                            )}
                        >
                            <MoonPhase dream={dream} />
                            <span className="min-w-0">
                                <span className={cn('block truncate text-[13px]', kept(dream) || dream.status === 'running' ? 'text-text' : 'text-dim')}>
                                    {titleOf(dream)}
                                </span>
                                <span className="block truncate text-[12px] text-faint">{dayAndTime(dream.started_at)}</span>
                            </span>
                        </Link>
                    ))}
                    {newest.length === PAGE && more && (
                        <Button variant="ghost" size="sm" className="mt-1 w-full" onClick={loadOlder}>{t('dreams.olderDreams')}</Button>
                    )}
                </nav>
                <SleepButton className="mt-2 w-full" />
            </Glass>

            <div className="min-w-0 flex-1 lg:overflow-y-auto lg:pr-0.5">
                <DreamDetail key={id} id={id} />
            </div>
        </div>
    );
}

function SleepButton({ className }) {
    const { isSleeping, isMovingMemory, toggleSleep } = useBrain();
    const toast = useToast();
    const run = () => toggleSleep()
        .catch((e) => toast.error(isSleeping ? t('dreams.couldNotWakeHer') : t('dreams.sheCouldNotDream'), e.message));
    return (
        <Button variant="outline" size="sm" className={className} onClick={run} disabled={isMovingMemory}>
            {isSleeping ? t('common.wakeHerUp') : t('dreams.putHerToSleepNow')}
        </Button>
    );
}

function DreamDetail({ id }) {
    const { dream, error } = useDream(id);
    const ended = dream && dream.status !== 'running' ? dream.id : 0;

    useEffect(() => { if (ended) markRead(ended); }, [ended]);

    if (!dream) {
        return error
            ? <Glass quiet className="rounded-b3"><EmptyState icon={Moon} title={t('dreams.couldNotReadThisDream')}>{error}</EmptyState></Glass>
            : <Skeleton className="h-96" />;
    }

    return <DreamReport dream={dream} />;
}
