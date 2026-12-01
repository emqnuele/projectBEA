/**
 * Which body this page draws.
 *
 * The OBS view follows the avatar settings. The companion view, inside the
 * dashboard, follows what the engine says can be drawn there, which also covers
 * an avatar that OBS or VTube Studio draws on stream.
 */

export function bodyFor(config, view) {
    if (view === 'companion') {
        return config.companion_body === 'model' || config.companion_body === 'png' ? config.companion_body : null;
    }
    if (config.avatar_backend === 'png' && config.png_render === 'stage') return 'png';
    return config.avatar_backend === 'model' && config.has_model ? 'model' : null;
}

/** Whether the saved settings change what the page is, rather than how it draws. */
export function needsReload(before, next, view, canSwapModel) {
    const body = bodyFor(next, view);
    if (body !== bodyFor(before, view)) return true;
    if (view !== 'companion' && (next.avatar_backend !== before.avatar_backend || next.png_render !== before.png_render)) return true;
    return body === 'model' && next.model_id !== before.model_id && !canSwapModel;
}
