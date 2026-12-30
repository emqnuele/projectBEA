import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, Copy, Moon } from 'lucide-react';
import { api, last } from '../api';
import { cn } from '../lib/cn';
import { titleOfDay } from '../lib/days';
import { placeName } from '../lib/dreams';
import { dayAndTime } from '../lib/format';
import { useBrain } from '../state/BrainProvider';
import { useToast } from '../state/ToastProvider';
import { Glass } from '../components/glass/Glass';
import { Button } from '../components/ui/controls';
import { EmptyState } from '../components/ui/feedback';
import Transcript from '../companion/Transcript';
import { savedItems, transcriptText } from '../companion/saved';
import { t } from '../i18n/index.js';

const PAGE = 100;

/** The day itself, read again when something more happens in it. */
function useDay(id, count) {
    const [answer, setAnswer] = useState(() => ({ id, day: last(() => api.day(id)) }));
    useEffect(() => {
        let current = true;
        api.day(id)
            .then((day) => { if (current) setAnswer({ id, day }); })
            .catch((e) => { if (current) setAnswer({ id, error: e.message }); });
        return () => { current = false; };
    }, [id, count]);
    // an answer for the day just left is not an answer for this one
    return answer.id === id ? answer : {};
}

/** Its lines, the last of them first, and the ones before when they are asked for. */
function useLines(id, room, count) {
    const [state, setState] = useState({ key: '', rows: [], more: false });
    const key = `${id}|${room}`;
    const toast = useToast();

    useEffect(() => {
        let current = true;
        api.dayMessages(id, { room, limit: PAGE })
            .then(({ messages }) => {
                if (!current) return;
                setState((was) => {
                    const joined = was.key === key && messages.some((m) => m.id === was.rows.at(-1)?.id);
                    // what was scrolled back to stays while the day goes on
                    return joined
                        ? { ...was, rows: [...was.rows.filter((m) => m.id < messages[0].id), ...messages] }
                        : { key, rows: messages, more: messages.length === PAGE };
                });
            })
            .catch((e) => {
                if (!current) return;
                toast.error(t('day.couldNotReadIt'), e.message);
                setState((was) => (was.key === key ? was : { key, rows: [], more: false }));
            });
        return () => { current = false; };
    }, [id, room, key, count, toast]);

    const ready = state.key === key;
    const first = ready ? state.rows[0]?.id : undefined;
    const earlier = useCallback(async () => {
        try {
            const { messages } = await api.dayMessages(id, { room, limit: PAGE, before: first });
            setState((was) => (was.key === key
                ? { ...was, rows: [...messages, ...was.rows], more: messages.length === PAGE } : was));
        } catch (e) {
            toast.error(t('day.couldNotReadIt'), e.message);
        }
    }, [id, room, key, first, toast]);

    return { rows: ready ? state.rows : null, earlier: ready && state.more ? earlier : null };
}

/** One of her days: what happened between a dream and the next, everywhere she was. */
export default function DayPage() {
    const { dayId } = useParams();
    return <Day key={dayId} id={dayId} />;
}

function Day({ id }) {
    const { name, status, overview } = useBrain();
    const toast = useToast();
    const [room, setRoom] = useState('');
    const count = status?.session_id === id ? overview?.day?.messages : 0;
    const { day, error } = useDay(id, count);
    const { rows, earlier } = useLines(id, room, count);
    const items = useMemo(() => savedItems(rows || []), [rows]);

    const copyAll = () => {
        const written = navigator.clipboard?.writeText(transcriptText(items, name))
            ?? Promise.reject(new Error(t('day.noClipboard')));
        written.then(() => toast.success(t('day.copied')))
            .catch(() => toast.error(t('day.couldNotCopyIt')));
    };

    if (error) {
        return <Glass quiet className="rounded-b3"><EmptyState title={t('day.couldNotReadIt')}>{error}</EmptyState></Glass>;
    }

    return (
        <Glass quiet className="mx-auto flex h-full w-full max-w-3xl flex-col overflow-hidden rounded-b4">
            <header className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-line px-4 py-2.5">
                <Link to="/dashboard/companion" aria-label={t('day.backToTheCompanion')} className="text-dim hover:text-text">
                    <ArrowLeft size={17} />
                </Link>
                <div className="min-w-0 flex-1">
                    <h1 className="truncate text-[13px] font-semibold">{day ? titleOfDay(day) : ''}</h1>
                    <p className="text-[12px] text-faint">
                        {day && (day.active
                            ? t('day.sheIsStillInIt', { name, since: dayAndTime(day.started_at) })
                            : t('day.fromTo', { from: dayAndTime(day.started_at), to: dayAndTime(day.ended_at) }))}
                    </p>
                </div>
                {day?.dream && (
                    <Link to={`/dashboard/dreams/${day.dream}`} className="inline-flex items-center gap-1.5 text-[12px] text-dim hover:text-text">
                        <Moon size={13} /> {t('day.theDreamThatWentOver')}
                    </Link>
                )}
                {items.length > 0 && (
                    <Button size="sm" variant="ghost" onClick={copyAll}>
                        <Copy size={13} /> {t('day.copyTheseLines')}
                    </Button>
                )}
            </header>

            {day?.page && (
                <details className="max-h-[45%] shrink-0 overflow-y-auto border-b border-line px-4 py-2.5">
                    <summary className="cursor-pointer text-[13px] text-dim hover:text-text">{t('day.herDiaryPage')}</summary>
                    <p className="mt-2 max-w-[70ch] whitespace-pre-wrap border-l border-line-strong pl-4 text-[13px] leading-relaxed text-dim">
                        {day.page}
                    </p>
                </details>
            )}

            {day?.rooms.length > 1 && (
                <div role="group" aria-label={t('day.where')} className="flex shrink-0 gap-1.5 overflow-x-auto border-b border-line px-4 py-2">
                    <Place label={t('day.everywhere')} count={day.messages + day.events} chosen={!room} onChoose={() => setRoom('')} />
                    {day.rooms.map((r) => (
                        <Place
                            key={r.room}
                            label={placeName(r.room, r.room === 'dashboard' ? [] : r.people.slice(0, 2))}
                            count={r.messages + r.events}
                            chosen={room === r.room}
                            onChoose={() => setRoom(r.room)}
                        />
                    ))}
                </div>
            )}

            <Transcript
                key={room}
                items={items}
                loaded={Boolean(rows)}
                name={name}
                placed
                onEarlier={earlier}
                earlierLabel={t('day.earlierLines')}
                empty={<EmptyState title={t('day.nothingToRead')}>{t('day.nothingWasSaidOrHappened')}</EmptyState>}
            />
        </Glass>
    );
}

function Place({ label, count, chosen, onChoose }) {
    return (
        <button
            onClick={onChoose}
            aria-pressed={chosen}
            className={cn(
                'shrink-0 rounded-full border px-3 py-1 text-[12px] transition-colors',
                chosen ? 'border-line-strong bg-fill-3 text-text' : 'border-line text-dim hover:text-text',
            )}
        >
            {label} <span className="tnum text-faint">{count}</span>
        </button>
    );
}
