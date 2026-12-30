// The dashboard is served by the brain itself, so calls go to its own origin.

import { said } from './i18n/engine.js';
import { t } from './i18n/index.js';
import { createKept, until } from './lib/kept.js';

// In `npm run dev` there is no backend on the vite origin, so point at the default.
// no vite env under the test runner
const env = import.meta.env || {};
export const API_BASE = env.VITE_API_BASE ?? (env.DEV ? 'http://localhost:8000' : '');

// the dev server is another origin, and only then must the session cookie be asked for by name
const CREDENTIALS = API_BASE ? 'include' : 'same-origin';

export class ApiError extends Error {
    constructor(message, { status = 0, url = '', retryAfter = 0 } = {}) {
        super(message);
        this.name = 'ApiError';
        this.status = status;
        this.url = url;
        this.retryAfter = retryAfter;
    }
}

// the brain refuses a write without it: a foreign page cannot add it unasked
const GUARD = { 'X-Bea-Request': '1' };

// a refused sign-in answers the form; any other 401 means the session is over
const SIGN_IN = new Set(['/auth/login', '/auth/setup', '/auth/open']);

let signedOut = null;

export function whenSignedOut(listener) {
    signedOut = listener;
    return () => { if (signedOut === listener) signedOut = null; };
}

async function failure(res, path, url) {
    let detail = `${res.status} ${res.statusText}`;
    try {
        const payload = await res.json();
        if (payload?.detail) {
            detail = Array.isArray(payload.detail)
                ? payload.detail.map(d => d.msg || d).join(', ')
                : payload.detail;
        }
    } catch { /* a non-JSON error body is still an error */ }
    if (res.status === 401 && !SIGN_IN.has(path)) {
        // what she remembers is not for whoever sits down next
        answers.forget();
        signedOut?.();
    }
    const retryAfter = Number(res.headers.get('Retry-After')) || 0;
    return new ApiError(said(detail), { status: res.status, url, retryAfter });
}

const answers = createKept();

// writes that change nothing any page has read: talking to her must not empty every screen
const CHANGES_NOTHING = /^\/(chat|audio|interrupt|companion\/listening|voices\/take|test\/.+)$/;
// who is signed in, and a key: asked every time
const NEVER_KEPT = /^\/auth\//;

let peeking = false;
let warming = false;

/**
 * What a read said last time, without asking: `last(() => api.plan())`. Undefined the
 * first time. It names the same call the page makes, so the two cannot drift apart.
 */
export function last(ask) {
    peeking = true;
    try { return ask(); } finally { peeking = false; }
}

/** Asks ahead of a page that is likely next, unless it was answered a moment ago. */
export function warm(ask) {
    warming = true;
    try { ask()?.catch(() => { /* the page will say it */ }); } finally { warming = false; }
}
const FRESH_MS = 10_000;

// Every failure used to end in console.error and a screen that kept lying.
// One place to turn a fetch into either data or an error worth showing.
export function request(path, { method = 'GET', body, signal } = {}) {
    if (method !== 'GET') return write(path, method, body, signal);
    if (peeking) return answers.last(path);
    if (warming && answers.fresher(path, FRESH_MS)) return undefined;
    if (NEVER_KEPT.test(path)) return ask(path, { signal }).then((res) => res.json());
    return until(answers.ask(path, async (tag) => {
        const res = await ask(path, { headers: tag ? { 'If-None-Match': tag } : undefined });
        if (res.status === 304) return { same: true };
        return { data: res.status === 204 ? null : await res.json(), tag: res.headers.get('ETag') };
    }), signal);
}

async function write(path, method, body, signal) {
    const changes = !CHANGES_NOTHING.test(path);
    // before too: what is read while it is being written may be either
    if (changes) answers.forget();
    try {
        const res = await ask(path, { method, body, signal });
        return res.status === 204 ? null : await res.json();
    } finally {
        if (changes) answers.forget();
    }
}

async function ask(path, { method = 'GET', body, signal, headers } = {}) {
    const url = `${API_BASE}${path}`;
    let res;
    try {
        res = await fetch(url, {
            method,
            signal,
            credentials: CREDENTIALS,
            headers: body instanceof FormData || body === undefined
                ? { ...GUARD, ...headers }
                : { ...GUARD, 'Content-Type': 'application/json' },
            body: body instanceof FormData ? body : body === undefined ? undefined : JSON.stringify(body),
        });
    } catch (e) {
        if (e.name === 'AbortError') throw e;
        throw new ApiError(t('api.theBrainIsNotAnswering'), { url });
    }
    if (!res.ok && res.status !== 304) throw await failure(res, path, url);
    return res;
}

// every stream and socket is opened here, so there is one place that knows how to reach the brain
export const openEvents = (path) =>
    new EventSource(`${API_BASE}${path}`, { withCredentials: CREDENTIALS === 'include' });

export function openSocket(path) {
    const url = new URL(`${API_BASE}${path}`, window.location.href);
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
    return new WebSocket(url);
}

// the file is the body: no multipart parser between the browser and the disk
async function upload(path, file) {
    const url = `${API_BASE}${path}`;
    let res;
    try {
        res = await fetch(url, {
            method: 'POST',
            credentials: CREDENTIALS,
            headers: { ...GUARD, 'Content-Type': 'application/octet-stream' },
            body: file,
        });
    } catch {
        throw new ApiError(t('api.theBrainIsNotAnswering'), { url });
    }
    answers.forget();
    if (!res.ok) throw await failure(res, path, url);
    return res.json();
}

export const api = {
    health: () => request('/health'),

    authSession: () => request('/auth/session'),
    login: (username, password) => request('/auth/login', { method: 'POST', body: { username, password } }),
    setupOwner: (account) => request('/auth/setup', { method: 'POST', body: account }),
    openWithTicket: (ticket) => request('/auth/open', { method: 'POST', body: { ticket } }),
    logout: () => request('/auth/logout', { method: 'POST' }),
    changePassword: (current, next) =>
        request('/auth/password', { method: 'POST', body: { current, new: next } }),
    stageKey: () => request('/auth/stage-key'),
    rotateStageKey: () => request('/auth/stage-key', { method: 'POST' }),
    status: (signal) => request('/status', { signal }),
    usage: (hours, signal) => request(`/usage?hours=${hours}`, { signal }),
    usageJobs: ({ since, purpose, order }, signal) => request(
        `/usage/jobs?${new URLSearchParams({ since, purpose: purpose || '', order })}`, { signal }),
    overview: (signal) => request('/overview', { signal }),

    config: () => request('/config'),
    saveConfig: (config) => {
        const writableConfig = { ...config };
        delete writableConfig.persona;
        return request('/config', { method: 'POST', body: { config: writableConfig } });
    },

    // who she is: the structured bits plus the one file that holds the prose
    persona: () => request('/persona'),
    savePersona: (patch) => request('/persona', { method: 'PUT', body: patch }),

    // the first run: a name, a key, and the ears that need none
    welcome: () => request('/first-run'),
    welcomeYou: (you) => request('/first-run/you', { method: 'POST', body: you }),
    welcomeMind: (mind) => request('/first-run/mind', { method: 'POST', body: mind }),
    welcomeLocal: () => request('/first-run/local'),
    canHear: () => request('/first-run/ears'),
    discord: () => request('/discord/setup'),
    connectDiscord: (token) => request('/discord/setup', { method: 'POST', body: { token } }),
    giveEars: () => request('/first-run/ears', { method: 'POST' }),

    // the process she runs in
    system: () => request('/system'),
    restart: () => request('/system/restart', { method: 'POST' }),
    makeIcon: () => request('/system/icon', { method: 'POST' }),
    turnOff: () => request('/system/stop', { method: 'POST' }),

    onboarding: () => request('/onboarding'),
    refinePersona: (body) => request('/persona/refine', { method: 'POST', body }),
    draftPersona: (answers) => request('/onboarding/draft', { method: 'POST', body: answers }),
    skipOnboarding: () => request('/onboarding/skip', { method: 'POST' }),

    // the schema the settings screens render themselves from
    settings: () => request('/settings'),
    settingsSection: (key) => request(`/settings/${encodeURIComponent(key)}`),
    saveSettings: (key, values) =>
        request(`/settings/${encodeURIComponent(key)}`, { method: 'POST', body: values }),

    history: (before) => request(before ? `/history?before=${before}` : '/history'),
    events: (limit) => request(`/events?limit=${limit}`),
    chat: (message, clientId) => request('/chat', { method: 'POST', body: { message, client_id: clientId } }),
    audio: (blob, filename, clientId) => {
        const form = new FormData();
        form.append('file', blob, filename);
        if (clientId) form.append('client_id', clientId);
        return request('/audio', { method: 'POST', body: form });
    },
    interrupt: () => request('/interrupt', { method: 'POST' }),
    listening: (active) => request('/companion/listening', { method: 'POST', body: { active } }),

    days: ({ limit = 30, before } = {}) => request(`/days?limit=${limit}${before ? `&before=${before}` : ''}`),
    day: (id) => request(`/days/${encodeURIComponent(id)}`),
    dayMessages: (id, asked = {}) => request(`/days/${encodeURIComponent(id)}/messages?${new URLSearchParams(
        Object.entries(asked).filter(([, value]) => value),
    )}`),
    renameDay: (id, title) => request(`/days/${encodeURIComponent(id)}`, { method: 'PATCH', body: { title } }),
    deleteDay: (id) => request(`/days/${encodeURIComponent(id)}`, { method: 'DELETE' }),

    skills: () => request('/skills'),
    toggleSkill: (name, enable) =>
        request(`/skills/${encodeURIComponent(name)}/toggle?enable=${enable}`, { method: 'POST' }),

    use: () => request('/presets'),
    applyPreset: (key, voice) => request(`/presets/${encodeURIComponent(key)}`, { method: 'POST', body: { voice } }),

    confirmPayout: (answer) => request('/director/payout/confirm', { method: 'POST', body: answer }),
    refusePayout: (answer) => request('/director/payout/refuse', { method: 'POST', body: answer }),
    directorScenes: (signal) => request('/director/scenes', { signal }),

    plan: () => request('/plan'),
    setDirective: (text) => request('/plan/directive', { method: 'POST', body: { text } }),
    addObjective: (text, detail = '') => request('/plan/objectives', { method: 'POST', body: { text, detail } }),
    updateObjective: (id, patch) => request(`/plan/objectives/${id}`, { method: 'PATCH', body: patch }),
    deleteObjective: (id) => request(`/plan/objectives/${id}`, { method: 'DELETE' }),
    reorderPlan: (ids) => request('/plan/order', { method: 'POST', body: { ids } }),
    resetPlan: () => request('/plan/reset', { method: 'POST' }),

    askMinecraft: () => request('/minecraft/ask', { method: 'POST' }),
    minecraftNow: () => request('/minecraft/now'),
    stopMinecraft: () => request('/minecraft/stop', { method: 'POST' }),

    dreamRun: () => request('/dream/run', { method: 'POST' }),
    dreams: ({ limit = 30, before } = {}, signal) =>
        request(`/dreams?limit=${limit}${before ? `&before=${before}` : ''}`, { signal }),
    dream: (id, signal) => request(`/dreams/${id}`, { signal }),
    dreamWake: () => request('/dream/wake', { method: 'POST' }),
    saveMemory: () => request('/memory/save', { method: 'POST' }),

    people: () => request('/memory/people'),
    mergePeople: (into, others = [], aliases = []) =>
        request('/memory/people/merge', { method: 'POST', body: { into, others, aliases } }),
    roster: (limit = 60) => request(`/memory/roster?limit=${limit}`),
    selfLore: () => request('/memory/self'),
    recall: (q, k = 8) => request(`/memory/search?q=${encodeURIComponent(q)}&k=${k}`),
    browse: (scope = 'diary', limit = 20) =>
        request(`/memory/browse?scope=${encodeURIComponent(scope)}&limit=${limit}`),

    // what she writes down, and the hand that corrects it
    person: (id, signal) => request(`/memory/people/${encodeURIComponent(id)}`, { signal }),
    updatePerson: (id, patch) => request(`/memory/people/${encodeURIComponent(id)}`, { method: 'PATCH', body: patch }),
    deletePerson: (id) => request(`/memory/people/${encodeURIComponent(id)}`, { method: 'DELETE' }),
    addPersonFact: (id, text) => request(`/memory/people/${encodeURIComponent(id)}/facts`, { method: 'POST', body: { text } }),
    editPersonFact: (id, factId, text) =>
        request(`/memory/people/${encodeURIComponent(id)}/facts/${factId}`, { method: 'PATCH', body: { text } }),
    deletePersonFact: (id, factId) =>
        request(`/memory/people/${encodeURIComponent(id)}/facts/${factId}`, { method: 'DELETE' }),
    endPersonFact: (id, factId, ended) =>
        request(`/memory/people/${encodeURIComponent(id)}/facts/${factId}/ended`, { method: 'PUT', body: { ended } }),
    unlinkAccount: (id, identity) =>
        request(`/memory/people/${encodeURIComponent(id)}/accounts?identity=${encodeURIComponent(identity)}`, { method: 'DELETE' }),
    setNoticed: (identity, noticed) => request('/memory/roster/noticed', { method: 'POST', body: { identity, noticed } }),
    forgetAccount: (identity) => request('/memory/roster/forget', { method: 'POST', body: { identity } }),
    entries: ({ scope = '', q = '', source = '', limit = 30, offset = 0 } = {}, signal) => {
        const params = new URLSearchParams({ scope, q, source, limit: String(limit), offset: String(offset) });
        return request(`/memory/entries?${params}`, { signal });
    },
    addEntry: (entry) => request('/memory/entries', { method: 'POST', body: entry }),
    editEntry: (id, text) => request(`/memory/entries/${id}`, { method: 'PATCH', body: { text } }),
    starEntry: (id, starred) => request(`/memory/entries/${id}/star`, { method: 'PUT', body: { starred } }),
    deleteEntry: (id) => request(`/memory/entries/${id}`, { method: 'DELETE' }),
    addSelfFact: (text) => request('/memory/self/facts', { method: 'POST', body: { text } }),
    editSelfFact: (id, text) => request(`/memory/self/facts/${id}`, { method: 'PATCH', body: { text } }),
    deleteSelfFact: (id) => request(`/memory/self/facts/${id}`, { method: 'DELETE' }),
    setProfile: (key, value) => request('/memory/self/profile', { method: 'PUT', body: { key, value } }),
    deleteProfile: (key) => request(`/memory/self/profile?key=${encodeURIComponent(key)}`, { method: 'DELETE' }),
    addHotFact: (text, hours) => request('/memory/self/hot', { method: 'POST', body: { text, hours } }),
    deleteHotFact: (id) => request(`/memory/self/hot/${id}`, { method: 'DELETE' }),
    agenda: () => request('/memory/agenda'),
    addAgenda: (item) => request('/memory/agenda', { method: 'POST', body: item }),
    updateAgenda: (id, patch) => request(`/memory/agenda/${id}`, { method: 'PATCH', body: patch }),
    deleteAgenda: (id) => request(`/memory/agenda/${id}`, { method: 'DELETE' }),
    memoryEvents: () => request('/memory/events'),
    addEvent: (event) => request('/memory/events', { method: 'POST', body: event }),
    updateEvent: (id, event) => request(`/memory/events/${id}`, { method: 'PUT', body: event }),
    deleteEvent: (id) => request(`/memory/events/${id}`, { method: 'DELETE' }),
    memoryModel: () => request('/memory/model'),
    changeMemoryModel: (model) => request('/memory/model', { method: 'POST', body: { model } }),
    matters: () => request('/memory/matters'),
    closeMatter: (id) => request(`/memory/matters/${id}/close`, { method: 'POST' }),
    memoryWindow: () => request('/memory/window'),
    memoryOverview: () => request('/memory/overview'),

    secrets: () => request('/secrets'),

    testLlm: () => request('/test/llm', { method: 'POST' }),
    testEars: (blob, filename) => {
        const form = new FormData();
        form.append('file', blob, filename);
        return request('/test/stt', { method: 'POST', body: form });
    },
    testTts: () => request('/test/tts', { method: 'POST' }),
    testObs: () => request('/test/obs', { method: 'POST' }),
    testVts: () => request('/test/vts', { method: 'POST' }),
    audioDevices: () => request('/audio/devices'),

    // staying current: what is new, applying it, and settling a prompt the
    // merge could not decide on its own
    updateStatus: (force = false) => request(`/update${force ? '?force=true' : ''}`),
    // exposed to the network, running new code asks for the password again
    startUpdate: (password) =>
        request('/update/apply', { method: 'POST', body: password ? { password } : undefined }),
    updateRun: () => request('/update/run'),
    review: (name) => request(`/update/reviews/${encodeURIComponent(name)}`),
    resolveReview: (name, choice, password = '') =>
        request(`/update/reviews/${encodeURIComponent(name)}`, { method: 'POST', body: { choice, password } }),

    // the same checks `bea --doctor` runs
    doctor: () => request('/doctor'),
    runDoctor: () => request('/doctor/run', { method: 'POST' }),

    // the stage: what she is drawn with
    stageConfig: () => request('/stage/config'),
    stageClips: () => request('/stage/clips'),
    library: () => request('/stage/library'),
    libraryDownloads: () => request('/stage/library/downloads'),
    libraryDownload: (id) => request('/stage/library/download', { method: 'POST', body: { id } }),
    librarySelect: (id) => request('/stage/library/select', { method: 'POST', body: { id } }),
    libraryDelete: (id) => request(`/stage/library/models/${encodeURIComponent(id)}`, { method: 'DELETE' }),
    libraryUpload: (kind, file) => upload(`/stage/library/${kind}/upload?name=${encodeURIComponent(file.name)}`, file),
    stageMoods: () => request('/stage/moods'),
    voices: () => request('/voices'),
    ears: () => request('/ears'),
    tuning: (language = '') => request(`/tuning?language=${encodeURIComponent(language)}`),
    startTuning: (voices, ears, language) => request('/tuning', { method: 'POST', body: { voices, ears, language } }),
    stopTuning: () => request('/tuning', { method: 'DELETE' }),
    takeVoice: (text, settings, mood) => request('/voices/take', { method: 'POST', body: { text, settings, mood } }),
    accountVoices: (provider) => request(`/voices/${encodeURIComponent(provider)}/account`),
    vtsModel: () => request('/vts/model'),
};
