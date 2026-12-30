/**
 * The conversation on screen, folded from sources that overlap.
 *
 * History says what was said once it has been. The live `talk` messages say it
 * while it happens, and the answer to a request says it once more, in no fixed
 * order with the other two. Every line appears once whichever arrived first: hers are
 * matched by the line id while live and by the history row afterwards, the
 * owner's by the id the page gave its own bubble. Pure: events in, state out.
 */

export const emptyTalk = { items: [], counter: 0 };

// history keeps who said it inside the text, which a bubble does not need
const SPEAKER = /^\[[^\]]*\](?: \([^)]*\):)?:? ?/;

export const spokenText = (content = '') => content.replace(SPEAKER, '');

function rowToItem(row) {
    const mine = row.role === 'user';
    return {
        key: row.id === undefined ? `${row.role}:${row.timestamp}` : `row:${row.id}`,
        who: row.role === 'assistant' ? 'her' : row.role === 'user' ? 'you' : 'note',
        text: mine ? spokenText(row.content) : row.content,
        ts: row.timestamp,
        rowId: row.id,
        name: row.name,
        room: row.room,
        phase: 'said',
    };
}

/** Whether history already carries this live item. */
function inHistory(item, rows) {
    if (item.rowId !== undefined && rows.some((r) => r.rowId === item.rowId)) return true;
    if (item.who !== 'you' || item.phase !== 'sent') return false;
    return rows.slice(-12).some((r) => r.who === 'you' && r.text === item.text);
}

function history(state, rows) {
    const known = new Map(state.items.filter((i) => i.rowId !== undefined).map((i) => [i.rowId, i]));
    const items = rows.map((row) => {
        const item = rowToItem(row);
        const live = known.get(item.rowId);
        // what was only heard live (a cut, a mute line) is not in history and is kept
        return live ? { ...item, key: live.key, lineId: live.lineId, phase: live.phase, heard: live.heard, voiced: live.voiced, mood: live.mood } : item;
    });
    // what somebody scrolled back to stays, as long as nothing is missing in between
    const joined = rows.some((row) => known.has(row.id));
    const before = joined ? state.items.filter((i) => i.rowId !== undefined && i.rowId < rows[0].id) : [];
    const pending = state.items.filter((i) => i.local && !before.includes(i) && !inHistory(i, items));
    return { ...state, items: [...before, ...items, ...pending] };
}

/** Older lines, put in front of what is already there. */
function earlier(state, rows) {
    const known = new Set(state.items.map((i) => i.rowId));
    return { ...state, items: [...rows.filter((row) => !known.has(row.id)).map(rowToItem), ...state.items] };
}

function replace(state, index, patch) {
    const items = state.items.slice();
    items[index] = { ...items[index], ...patch };
    return { ...state, items };
}

function append(state, item) {
    return { counter: state.counter + 1, items: [...state.items, { local: true, ...item }] };
}

const find = (state, predicate) => state.items.findIndex(predicate);

const lineIndex = (state, lineId) => find(state, (i) => i.lineId === lineId);

const bubbleIndex = (state, clientId) => (clientId ? find(state, (i) => i.clientId === clientId) : -1);

function heard(state, event) {
    const at = bubbleIndex(state, event.client_id);
    const ts = new Date(event.ts * 1000).toISOString();
    const patch = { text: event.text, phase: 'sent', percId: event.id, spoken: event.spoken, ts };
    if (at >= 0) return replace(state, at, patch);
    if (state.items.some((i) => i.percId === event.id)) return state;
    return append(state, { key: `heard:${event.id}`, who: 'you', ...patch });
}

function writing(state, event) {
    const at = lineIndex(state, event.line_id);
    if (at < 0) {
        return append(state, {
            key: `line:${event.line_id}`, who: 'her', lineId: event.line_id, text: event.text,
            mood: event.mood, phase: 'writing', ts: new Date().toISOString(),
        });
    }
    if (state.items[at].phase !== 'writing') return state;
    return replace(state, at, { text: event.text, mood: event.mood });
}

function said(state, event) {
    const at = lineIndex(state, event.line_id);
    const already = event.id != null && find(state, (i) => i.rowId === event.id);
    if (already !== false && already >= 0 && already !== at) {
        // history got there first: the live copy goes, the row keeps its place
        const merged = replace(state, already, { mood: event.mood, lineId: event.line_id });
        return at < 0 ? merged : { ...merged, items: merged.items.filter((_, i) => i !== at) };
    }
    const patch = {
        text: event.text, mood: event.mood, rowId: event.id ?? undefined, route: event.route,
        ts: new Date(event.ts * 1000).toISOString(),
    };
    if (at < 0) {
        return append(state, { key: `line:${event.line_id}`, who: 'her', lineId: event.line_id, phase: 'said', ...patch });
    }
    return replace(state, at, { ...patch, phase: state.items[at].phase === 'cut' ? 'cut' : 'said' });
}

function cut(state, event) {
    const at = lineIndex(state, event.line_id);
    // a line this chat never had: something she said out loud to somebody else
    if (at < 0) return state;
    return replace(state, at, { phase: 'cut', heard: event.heard });
}

function live(state, event) {
    switch (event.phase) {
        case 'heard': return heard(state, event);
        case 'writing': return writing(state, event);
        case 'said': return said(state, event);
        case 'cut': return cut(state, event);
        case 'voiced': {
            const at = lineIndex(state, event.line_id);
            return at < 0 ? state : replace(state, at, { voiced: event.voiced });
        }
        case 'dropped':
            return {
                ...state,
                items: state.items.filter((i) => i.lineId !== event.line_id || i.phase === 'cut'),
            };
        default: return state;
    }
}

/** The answer to a request, which only matters for what the stream cannot say. */
function answered(state, { clientId, content, lineId, rowId, transcript, mood, asleep }) {
    let next = state;
    const at = bubbleIndex(state, clientId);
    if (at >= 0) {
        const item = state.items[at];
        if (item.phase === 'transcribing') {
            if (!transcript) return { ...state, items: state.items.filter((_, i) => i !== at) };
            next = replace(state, at, { text: transcript, phase: 'sent' });
        } else if (item.phase === 'sending') {
            next = replace(state, at, { phase: 'sent' });
        }
    }
    const since = at < 0 ? 0 : at + 1;
    const after = next.items.slice(since);
    if (content?.trim()) {
        // told apart by which line it is, never by its words: she may say the same thing twice
        if (next.items.some((i) => (lineId && i.lineId === lineId) || (rowId !== undefined && i.rowId === rowId))) return next;
        // the stream is late or down: show what the request brought back, as the line it is
        return append(next, {
            key: lineId ? `line:${lineId}` : `reply:${next.counter}`, who: 'her', lineId, rowId, text: content, mood, phase: 'said', ts: new Date().toISOString(),
        });
    }
    // a turn that failed already says why, and silence was not her choice
    if (after.some((i) => i.who === 'her' || i.kind === 'trouble')) return next;
    return append(next, {
        key: `quiet:${next.counter}`, who: 'note', kind: asleep ? 'asleep' : 'silence', ts: new Date().toISOString(),
    });
}

function withoutLastSilence(state) {
    if (state.items.at(-1)?.kind !== 'silence') return state;
    return { ...state, items: state.items.slice(0, -1) };
}

export function talkReducer(state, action) {
    switch (action.type) {
        case 'history': return history(state, action.rows);
        case 'earlier': return earlier(state, action.rows);
        case 'live': return live(state, action.event);
        case 'send':
            return append(state, {
                key: `own:${action.clientId}`, who: 'you', clientId: action.clientId, text: action.text,
                phase: 'sending', ts: action.ts,
            });
        case 'take':
            return append(state, {
                key: `own:${action.clientId}`, who: 'you', clientId: action.clientId, text: '',
                phase: 'transcribing', spoken: true, ts: action.ts,
            });
        case 'answered': return answered(state, action);
        case 'failed': {
            const at = bubbleIndex(state, action.clientId);
            return at < 0 ? state : replace(state, at, { phase: 'failed', error: action.message });
        }
        case 'trouble':
            if (state.items.some((i) => i.key === `trouble:${action.id}`)) return state;
            // the request can come back before the stream says what went wrong
            return append(withoutLastSilence(state), {
                key: `trouble:${action.id}`, who: 'note', kind: 'trouble', text: action.message,
                ts: new Date(action.ts * 1000).toISOString(),
            });
        default: return state;
    }
}

/** A cut line as two parts: what reached the room and what never did. */
export function cutParts(item) {
    const text = item.text || '';
    const reached = item.heard || '';
    if (!text.startsWith(reached)) return { heard: reached, unheard: '' };
    return { heard: reached, unheard: text.slice(reached.length) };
}
