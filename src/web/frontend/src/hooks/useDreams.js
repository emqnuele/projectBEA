import { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { useBrain } from '../state/BrainProvider';

// one answer from the model becomes a dozen steps at once: read them together
const SETTLE_MS = 250;

/** The newest thing the live feed said about a dream. */
export function useDreamEvent() {
    const { events } = useBrain();
    return useMemo(() => events.find((e) => e.source === 'dream'), [events]);
}

/** What `read` answers, asked again whenever a dream moves on. */
function useDreaming(read) {
    const { isSleeping, streamOpened } = useBrain();
    const pulse = useDreamEvent()?.id;
    const [state, setState] = useState({ data: null, error: '' });

    useEffect(() => {
        const gone = new AbortController();
        const timer = setTimeout(() => {
            read(gone.signal)
                .then((data) => setState({ data, error: '' }))
                .catch((e) => {
                    // what is already on screen is still true
                    if (e.name !== 'AbortError') setState((was) => ({ ...was, error: e.message }));
                });
        }, SETTLE_MS);
        return () => { clearTimeout(timer); gone.abort(); };
    }, [read, pulse, isSleeping, streamOpened]);

    return state;
}

const readLatest = (signal) => api.dreams({ limit: 1 }, signal).then((d) => d.dreams[0] || null);
const readNewest = (signal) => api.dreams({ limit: 30 }, signal).then((d) => d.dreams);

export const useLatestDream = () => useDreaming(readLatest).data;
export const useDreamList = () => useDreaming(readNewest);

export function useDream(id) {
    const read = useMemo(
        () => (signal) => (id ? api.dream(id, signal) : Promise.resolve(null)), [id]);
    const { data, error } = useDreaming(read);
    // the one picked before this stays in state until the new one lands
    return { dream: data?.id === id ? data : null, error };
}
