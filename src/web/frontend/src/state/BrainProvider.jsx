import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { api, openEvents } from '../api';
import { useDialog } from './DialogProvider';
import { mergeBatch, sameBut } from '../lib/feed';
import { pollWhileVisible } from '../lib/poll';
import { chooseLanguage, t } from '../i18n/index.js';

const BrainContext = createContext(null);

export function useBrain() {
    const value = useContext(BrainContext);
    if (!value) throw new Error('useBrain must be used inside <BrainProvider>');
    return value;
}

// how long after a thought she still counts as thinking
const THINKING_S = 6;
const EVENT_LIMIT = 400;
// ids remembered to drop a replayed event; more than the server can ever replay
const SEEN_LIMIT = 2000;
const STATUS_EVERY = 1500;
const OVERVIEW_EVERY = 8000;
const HIDDEN_STATUS_EVERY = 10_000;
// the backlog lands as 200 messages: one render for each burst, not for each line
const BATCH_MS = 50;

/**
 * One connection to the brain for the whole app.
 *
 * Every page used to open its own EventSource and its own timer — chat polled
 * /status twice a second on top of it. Here the stream is opened once, the two
 * snapshots are polled in one place, and reachability is a piece of shared
 * state instead of a console message nobody sees.
 */
export function BrainProvider({ children }) {
    const dialog = useDialog();
    const [events, setEvents] = useState([]);
    const [streaming, setStreaming] = useState(false);
    const [status, setStatus] = useState(null);
    const [overview, setOverview] = useState(null);
    const [connection, setConnection] = useState('connecting');
    // her name is chrome on every screen, so it lives with the rest of the
    // shared state rather than being fetched by each of them
    const [persona, setPersona] = useState(null);
    // a clock that only moves when we hear from the brain, so anything derived
    // from 'how long ago' stays a pure function of state
    const [now, setNow] = useState(() => Date.now() / 1000);

    const seen = useRef(new Set());
    // her words arrive on the same stream; whoever shows a conversation listens here
    const talkListeners = useRef(new Set());
    // how many times the stream has opened: what was said while it was down is in history
    const [streamOpened, setStreamOpened] = useState(0);

    const subscribeTalk = useCallback((listener) => {
        talkListeners.current.add(listener);
        return () => talkListeners.current.delete(listener);
    }, []);

    const incoming = useRef([]);
    const flushTimer = useRef(null);

    const pushEvent = useCallback((event) => {
        if (!event || seen.current.has(event.id)) return;
        seen.current.add(event.id);
        // the server only replays its last 200, so older ids can never come back
        if (seen.current.size > SEEN_LIMIT) {
            seen.current.delete(seen.current.values().next().value);
        }
        incoming.current.push(event);
        flushTimer.current ??= setTimeout(() => {
            const batch = incoming.current.splice(0);
            flushTimer.current = null;
            setEvents((prev) => mergeBatch(prev, batch, EVENT_LIMIT));
        }, BATCH_MS);
    }, []);

    // --- the live feed ---
    useEffect(() => {
        let source;
        let pollTimer;

        const startPolling = () => {
            if (pollTimer) return;
            const tick = async () => {
                try {
                    (await api.events(EVENT_LIMIT)).forEach(pushEvent);
                } catch { /* the connection banner already says it */ }
            };
            tick();
            pollTimer = setInterval(tick, 3000);
        };

        try {
            source = openEvents('/events/stream?backlog=200');
            source.onopen = () => {
                setStreaming(true);
                setStreamOpened((n) => n + 1);
            };
            source.onmessage = (message) => pushEvent(JSON.parse(message.data));
            source.addEventListener('talk', (message) => {
                const event = JSON.parse(message.data);
                talkListeners.current.forEach((listener) => listener(event));
            });
            source.onerror = () => {
                setStreaming(false);
                // EventSource retries by itself; only fall back if it never opened
                if (source.readyState === EventSource.CLOSED) startPolling();
            };
        } catch {
            startPolling();
        }

        return () => {
            source?.close();
            if (pollTimer) clearInterval(pollTimer);
        };
    }, [pushEvent]);

    // --- the snapshots ---
    const refreshStatus = useCallback(async (signal) => {
        try {
            const next = await api.status(signal);
            // it is asked every second and a half, and only the clock in it moves:
            // the same status is the same object, and no screen is drawn again
            setStatus((was) => (sameBut('uptime', was, next) ? was : next));
            setNow(Date.now() / 1000);
            setConnection('online');
        } catch (e) {
            if (e.name !== 'AbortError') setConnection('offline');
        }
    }, []);

    const refreshOverview = useCallback(async (signal) => {
        try {
            const data = await api.overview(signal);
            setOverview(data);
            setConnection('online');
            return data;
        } catch (e) {
            if (e.name !== 'AbortError') setConnection('offline');
            return null;
        }
    }, []);

    useEffect(() => {
        const controller = new AbortController();
        refreshStatus(controller.signal);
        refreshOverview(controller.signal);
        const stopStatus = pollWhileVisible(() => refreshStatus(controller.signal), STATUS_EVERY,
            { hiddenEvery: HIDDEN_STATUS_EVERY });
        const stopOverview = pollWhileVisible(() => refreshOverview(controller.signal), OVERVIEW_EVERY);
        return () => {
            controller.abort();
            stopStatus();
            stopOverview();
        };
    }, [refreshStatus, refreshOverview]);

    // --- the controls that must work from anywhere ---
    const interrupt = useCallback(async () => {
        await api.interrupt();
        await refreshStatus();
    }, [refreshStatus]);

    const toggleSleep = useCallback(async () => {
        const sleeping = status?.is_sleeping;
        if (sleeping) {
            const sure = await dialog.confirm({
                title: t('brain.wakeHerUpMidDream'),
                message: t('brain.sheWasHavingSuchA'),
                confirmLabel: t('brain.wakeHerAnyway'),
                cancelLabel: t('brain.letHerDream'),
            });
            if (!sure) return;
            await api.dreamWake();
        } else {
            // it answers once the dream is over; the status poll shows her asleep meanwhile
            const { status: outcome, result } = await api.dreamRun();
            if (outcome === 'error') throw new Error(result?.error || t('brain.theEngineGaveNoReason'));
        }
        await refreshStatus();
        await refreshOverview();
    }, [dialog, status?.is_sleeping, refreshStatus, refreshOverview]);

    const refreshPersona = useCallback(async () => {
        try {
            setPersona(await api.persona());
        } catch { /* the chrome falls back to the shipped name */ }
    }, []);

    useEffect(() => { refreshPersona(); }, [refreshPersona]);

    // the interface follows the language she is set to, from wherever it is changed
    const language = overview?.engine?.language;
    useEffect(() => { if (language) chooseLanguage(language); }, [language]);

    // the clock stops here: what goes out only changes when she starts or stops
    const latest = useMemo(() => events.find((e) => e.source !== 'attention'), [events]);
    const thinking = latest && now - latest.timestamp < THINKING_S
        && (latest.category === 'thought' || latest.category === 'input') ? latest : null;

    const value = useMemo(() => ({
        events,
        streaming,
        status,
        thinking,
        overview,
        connection,
        persona,
        name: persona?.name || 'Bea',
        refreshPersona,
        subscribeTalk,
        streamOpened,
        isSpeaking: Boolean(status?.is_speaking),
        // she stands still as in her sleep, but nobody can wake her and it is no dream
        isSleeping: Boolean(status?.is_sleeping) && !status?.is_moving_memory,
        isMovingMemory: Boolean(status?.is_moving_memory),
        isDozing: Boolean(status?.is_dozing),
        activeSkills: status?.active_skills || [],
        refreshStatus,
        refreshOverview,
        interrupt,
        toggleSleep,
    }), [events, streaming, status, overview, connection, persona, thinking, refreshStatus,
        refreshOverview, refreshPersona, interrupt, toggleSleep, subscribeTalk, streamOpened]);

    return <BrainContext.Provider value={value}>{children}</BrainContext.Provider>;
}

/** Events narrowed to one concern, without another subscription. */
export function useEventFeed({ sources, categories, limit = 200 } = {}) {
    const { events, streaming } = useBrain();
    return useMemo(() => {
        let list = events;
        if (sources) list = list.filter((e) => sources.includes(e.source));
        if (categories) list = list.filter((e) => categories.includes(e.category));
        return { events: list.slice(0, limit), streaming };
    }, [events, sources, categories, limit, streaming]);
}
