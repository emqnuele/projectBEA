/**
 * How the browser source proves it may watch her.
 *
 * The key travels in the fragment of its address, which no server ever sees, and
 * is traded for a cookie that the stream and the model files are fetched with.
 */

export function stageKeyFrom(hash) {
    return new URLSearchParams(String(hash || '').replace(/^#/, '')).get('key') || '';
}

/** False when a key was there and the engine would not take it. */
export async function signInStage(hash, send = fetch) {
    const key = stageKeyFrom(hash);
    // the dashboard's own preview arrives signed in, and a local setup needs nothing
    if (!key) return true;
    try {
        const response = await send('/stage/session', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-Bea-Request': '1' },
            body: JSON.stringify({ key }),
        });
        return response.ok;
    } catch {
        return false;
    }
}
