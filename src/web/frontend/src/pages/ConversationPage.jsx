import React, { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Copy } from 'lucide-react';
import { api, last } from '../api';
import { useBrain } from '../state/BrainProvider';
import { useToast } from '../state/ToastProvider';
import { Glass } from '../components/glass/Glass';
import { Button } from '../components/ui/controls';
import { EmptyState } from '../components/ui/feedback';
import Transcript from '../companion/Transcript';
import { savedItems, transcriptText } from '../companion/saved';
import { t } from '../i18n/index.js';

// the engine sends at most this many lines of one conversation
const MOST_LINES = 500;

const savedAs = (id, rows, sessions) => ({ id, items: savedItems(rows), session: sessions.find((s) => s.id === id) });

function kept(id) {
    const rows = last(() => api.sessionMessages(id));
    const sessions = last(() => api.sessions());
    return rows && sessions ? savedAs(id, rows, sessions) : { id: null };
}

function useSaved(sessionId) {
    const [answer, setAnswer] = useState(() => kept(sessionId));
    useEffect(() => {
        let current = true;
        setAnswer((was) => (was.id === sessionId ? was : kept(sessionId)));
        Promise.all([api.sessionMessages(sessionId), api.sessions()])
            .then(([rows, sessions]) => {
                if (!current) return;
                setAnswer(savedAs(sessionId, rows, sessions));
            })
            .catch((e) => { if (current) setAnswer({ id: sessionId, error: e.message }); });
        return () => { current = false; };
    }, [sessionId]);
    // an answer for the conversation just left is not an answer for this one
    return answer.id === sessionId ? answer : null;
}

export default function ConversationPage() {
    const { sessionId } = useParams();
    const { name, status, refreshStatus, refreshOverview } = useBrain();
    const toast = useToast();
    const navigate = useNavigate();
    const saved = useSaved(sessionId);
    const open = status?.session_id === sessionId;

    const carryOn = useCallback(async () => {
        try {
            await api.activateSession(sessionId);
            await Promise.all([refreshStatus(), refreshOverview()]);
            navigate('/dashboard/companion');
        } catch (e) {
            toast.error(t('conversation.couldNotOpenThatConversation'), e.message);
        }
    }, [sessionId, refreshStatus, refreshOverview, navigate, toast]);

    const copyAll = () => {
        const written = navigator.clipboard?.writeText(transcriptText(saved.items, name))
            ?? Promise.reject(new Error(t('conversation.noClipboard')));
        written.then(() => toast.success(t('conversation.conversationCopied')))
            .catch(() => toast.error(t('conversation.couldNotCopyIt')));
    };

    const title = saved?.session?.title?.trim() || saved?.session?.preview || t('conversation.conversation');

    return (
        <Glass quiet className="mx-auto flex h-full w-full max-w-3xl flex-col overflow-hidden rounded-b4">
            <header className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-line px-4 py-2.5">
                <Link to="/dashboard/companion" aria-label={t('conversation.backToTheCompanion')} className="text-dim hover:text-text">
                    <ArrowLeft size={17} />
                </Link>
                <div className="min-w-0 flex-1">
                    <h1 className="truncate text-[13px] font-semibold">{title}</h1>
                    <p className="text-[12px] text-faint">
                        {open ? t('conversation.thisIsTheOpenConversation') : t('conversation.readingOnlyIsNotIn', { name })}
                    </p>
                </div>
                {saved?.items?.length > 0 && (
                    <Button size="sm" variant="ghost" onClick={copyAll}>
                        <Copy size={13} /> {t('conversation.copyAll')}
                    </Button>
                )}
                {!open && saved && !saved.error && (
                    <Button size="sm" variant="outline" onClick={carryOn}>{t('conversation.continueThisConversation')}</Button>
                )}
            </header>

            {saved?.error ? (
                <EmptyState title={t('conversation.couldNotReadIt')}>{saved.error}</EmptyState>
            ) : (
                <>
                    {saved?.items.length >= MOST_LINES && (
                        <p className="border-b border-line px-4 py-1.5 text-[12px] text-faint">
                            {t('conversation.showingTheLastLines', { MOST_LINES })}
                        </p>
                    )}
                    <Transcript
                        items={saved?.items || []}
                        loaded={Boolean(saved)}
                        name={name}
                        dated
                        empty={(
                            <EmptyState title={t('conversation.nothingToRead')}>
                                {t('conversation.neitherOfYouSaidAnything')}
                            </EmptyState>
                        )}
                    />
                </>
            )}
        </Glass>
    );
}
