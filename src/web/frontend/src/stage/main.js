/**
 * The browser source: one page that draws whatever the engine says she is.
 *
 * It always renders the caption, and the 3D body only when that is the chosen
 * backend — the renderer is imported dynamically so a PNG setup never downloads
 * three.js at all.
 */

import './stage.css';
import { signInStage } from './access.js';
import { createCaption } from './caption.js';
import { bodyFor, needsReload } from './choice.js';
import { connect, stageConfig } from './connection.js';

const root = document.getElementById('stage');
const params = new URLSearchParams(window.location.search);

// ?hud=0 hides the connection warning, for the preview inside the dashboard
const quiet = params.get('hud') === '0';
// ?debug=1 logs when each patch lands, in wall-clock ms, to line up with the engine's log
const debug = params.get('debug') === '1';
// ?preview=<model id> draws a model from the library for the dashboard to try on, and never goes live
const preview = params.get('preview');
// ?view=companion is the dashboard's own window on her, which writes her words itself
const view = params.get('view');

const signIn = () => signInStage(window.location.hash);
await signIn();
const config = await stageConfig();
const caption = view === 'companion'
    ? { say() {}, restore() {}, update() {} }
    : createCaption(root, config);
const body = bodyFor(config, view);

let offline = null;
function warn(message) {
    if (quiet) return;
    if (!offline) {
        offline = document.createElement('div');
        offline.className = 'offline';
        root.appendChild(offline);
    }
    offline.textContent = message;
}

function clearWarning() {
    offline?.remove();
    offline = null;
}

function modelUrl(id) {
    // the id is in the url so a new file at the same path is never served from the cache
    return `/stage/model?v=${encodeURIComponent(id || '')}`;
}

// a browser source is composited on stream, so only the dashboard's own frames show it
const showsLoading = quiet || preview || view === 'companion';

async function loadAvatar(options) {
    const spinner = showsLoading ? document.createElement('div') : null;
    if (spinner) {
        spinner.className = 'loading';
        spinner.setAttribute('role', 'status');
        spinner.setAttribute('aria-label', 'Loading the model');
        root.appendChild(spinner);
    }
    try {
        const { createAvatar } = await import('./avatar.js');
        return await createAvatar(root, options);
    } finally {
        spinner?.remove();
    }
}

let avatar = null;
if (preview) {
    try {
        const url = preview === 'active' ? modelUrl(config.model_id)
            : `/stage/library/models/${encodeURIComponent(preview)}/file`;
        avatar = await loadAvatar({ ...config, model_url: url });
    } catch (error) {
        console.error('[stage] the preview did not start', error);
        warn(`Preview: ${error.message}`);
    }
} else if (body === 'png') {
    const { createPngTuber } = await import('./pngtuber.js');
    avatar = createPngTuber(root, config);
} else if (body === 'model') {
    try {
        avatar = await loadAvatar({
            ...config, model_url: modelUrl(config.model_id), fit_width: view === 'companion',
            spare_the_page: view === 'companion',
        });
    } catch (error) {
        console.error('[stage] the 3D renderer did not start', error);
        warn(`3D renderer: ${error.message}`);
    }
}

let current = config;

/** Settings were saved. Apply what can be applied; reload for what cannot. */
function applyConfig(next) {
    const before = current;
    current = next;

    // a different body changes what the page *is* rather than how it draws
    if (needsReload(before, next, view, Boolean(avatar?.swapModel))) {
        window.location.reload();
        return;
    }

    caption.update(next);
    avatar?.setLook(next);
    if (next.model_id !== before.model_id && avatar?.swapModel) {
        // the old model stays on stage until the new one is ready to be drawn
        avatar.swapModel(modelUrl(next.model_id)).then(clearWarning).catch((error) => {
            console.error('[stage] the new model did not load; keeping the old one', error);
            warn(`New model: ${error.message}`);
        });
    }
}

if (config.refused) {
    // nothing to draw without her settings: try again from the top, key and all
    warn('This stage link no longer works: copy it again from the dashboard');
    setTimeout(() => window.location.reload(), 60000);
} else if (preview) {
    // only the dashboard that opened this page may drive it
    window.addEventListener('message', (event) => {
        if (event.origin !== window.location.origin || event.data?.type !== 'bea-preview') return;
        if (event.data.look) avatar?.setLook({ ...config, ...event.data.look });
        if (event.data.patch) avatar?.apply(event.data.patch, { animate: true });
    });
    // the model has loaded: from here on what the dashboard sends lands
    window.parent?.postMessage({ type: 'bea-preview-ready', ok: Boolean(avatar) }, window.location.origin);
} else {
    connect({
        onStatus: ({ connected }) => (connected ? clearWarning() : warn('Not connected to the engine')),

        // how she looks *now*: put it on screen without acting it out
        onSnapshot: (state) => {
            caption.restore(state.caption, state.caption_id);
            avatar?.apply(state, { animate: false });
        },

        onPatch: (patch) => {
            if (debug) console.debug(`[stage] ${Date.now()} patch`, Object.keys(patch).join(','), patch.mouth_sync || patch.state || '');
            if (patch.config) applyConfig(patch.config);
            if ('caption' in patch) caption.say(patch.caption, patch.caption_id);
            avatar?.apply(patch, { animate: true });
        },
    }, { resume: signIn });
}
