/**
 * The engine's side of the browser source.
 *
 * One EventSource, which reconnects on its own — that is the whole reason this
 * is SSE and not a WebSocket. A snapshot arrives first and says how she looks
 * right now; everything after it is a patch.
 */

const RETRY_MS = 5000;
const RETRY_CEILING_MS = 60000;

export function connect({ onSnapshot, onPatch, onStatus }, {
    resume = async () => {}, Source = EventSource, later = setTimeout,
} = {}) {
    let source = null;
    let timer = null;
    let wait = RETRY_MS;
    let stopped = false;

    const open = () => {
        source = new Source('/stage/stream');

        source.onopen = () => {
            wait = RETRY_MS;
            onStatus?.({ connected: true });
        };

        source.onerror = () => {
            // EventSource retries by itself; say so rather than tearing it down
            onStatus?.({ connected: false });
            // a refusal is the exception: it closes the source for good
            if (source.readyState !== Source.CLOSED || timer !== null || stopped) return;
            timer = later(async () => {
                timer = null;
                await resume();
                if (!stopped) open();
            }, wait);
            wait = Math.min(wait * 2, RETRY_CEILING_MS);
        };

        source.onmessage = (event) => {
            let payload;
            try {
                payload = JSON.parse(event.data);
            } catch {
                return;
            }
            if (payload.type === 'snapshot') onSnapshot?.(payload);
            else onPatch?.(payload);
        };
    };

    open();
    return () => {
        stopped = true;
        source?.close();
    };
}

export async function stageConfig() {
    try {
        const response = await fetch('/stage/config');
        if (!response.ok) return { refused: response.status === 401 };
        return await response.json();
    } catch {
        return {};
    }
}
