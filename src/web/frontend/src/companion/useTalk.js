import { useCallback, useEffect, useReducer, useRef, useState } from 'react';
import { api, last } from '../api';
import { useBrain } from '../state/BrainProvider';
import { useToast } from '../state/ToastProvider';
import { emptyTalk, talkReducer } from './talk';
import { t } from '../i18n/index.js';

// how many lines the engine sends at a time
const PAGE = 50;

let sequence = 0;

// crypto.randomUUID needs a secure page, and a dashboard opened over the lan is not one
const bubbleId = () => {
    sequence += 1;
    return `${Date.now().toString(36)}-${sequence}-${Math.random().toString(36).slice(2, 8)}`;
};

/** The conversation: history, the live stream, and what this window sends into it. */
export function useTalk() {
    const [state, dispatch] = useReducer(talkReducer, emptyTalk, (empty) => {
        const rows = last(() => api.history());
        return rows ? talkReducer(empty, { type: 'history', rows }) : empty;
    });
    const [loaded, setLoaded] = useState(() => Boolean(last(() => api.history())));
    const [more, setMore] = useState(null);
    const [waiting, setWaiting] = useState(0);
    const { status, events, subscribeTalk, streamOpened } = useBrain();
    const toast = useToast();
    const asleep = useRef(false);
    const openedAt = useRef(null);

    useEffect(() => { asleep.current = Boolean(status?.is_sleeping); }, [status?.is_sleeping]);

    useEffect(() => subscribeTalk((event) => dispatch({ type: 'live', event })), [subscribeTalk]);

    useEffect(() => {
        let current = true;
        api.history()
            .then((rows) => {
                if (!current) return;
                dispatch({ type: 'history', rows });
                setMore((was) => was ?? rows.length >= PAGE);
            })
            .catch((e) => { if (current) toast.error(t('useTalk.couldNotLoadTheConversation'), e.message); })
            .finally(() => { if (current) setLoaded(true); });
        return () => { current = false; };
    }, [streamOpened, toast]);

    const oldest = state.items.find((i) => i.rowId !== undefined)?.rowId;
    const earlier = useCallback(async () => {
        try {
            const rows = await api.history(oldest);
            dispatch({ type: 'earlier', rows });
            setMore(rows.length >= PAGE);
        } catch (e) {
            toast.error(t('useTalk.couldNotLoadTheConversation'), e.message);
        }
    }, [oldest, toast]);

    // what went wrong in a turn is said where the turn was expected, in the engine's own words
    useEffect(() => {
        openedAt.current ??= Date.now() / 1000;
        events
            .filter((e) => e.category === 'error' && e.source === 'consciousness' && e.metadata?.page
                && !e.metadata.tool && !e.metadata.tools && e.timestamp > openedAt.current)
            .reverse()
            .forEach((e) => dispatch({ type: 'trouble', id: e.id, message: e.message, ts: e.timestamp }));
    }, [events]);

    const ask = useCallback(async (clientId, request) => {
        setWaiting((n) => n + 1);
        try {
            const { response } = await request();
            dispatch({
                type: 'answered', clientId, content: response?.content, mood: response?.mood,
                lineId: response?.line_id, rowId: response?.id ?? undefined,
                transcript: response?.user_transcript, asleep: asleep.current,
            });
        } catch (e) {
            dispatch({ type: 'failed', clientId, message: e.message });
        } finally {
            setWaiting((n) => n - 1);
        }
    }, []);

    const send = useCallback((text) => {
        const clientId = bubbleId();
        dispatch({ type: 'send', clientId, text, ts: new Date().toISOString() });
        return ask(clientId, () => api.chat(text, clientId));
    }, [ask]);

    const sendTake = useCallback((blob, extension) => {
        const clientId = bubbleId();
        dispatch({ type: 'take', clientId, ts: new Date().toISOString() });
        return ask(clientId, () => api.audio(blob, `recording.${extension}`, clientId));
    }, [ask]);

    return { items: state.items, loaded, earlier: more ? earlier : null, waiting: waiting > 0, send, sendTake };
}
