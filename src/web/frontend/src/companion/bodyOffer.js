import { t } from '../i18n/index.js';

/** What can be done, from the companion screen, about her having nothing to show. */

export function bodyOffer(config, library) {
    // with pictures on the stage a model is not what gets drawn, so only settings can help
    if (config?.avatar_backend === 'png' && config?.png_render === 'stage') return { kind: 'settings' };
    if (!library) return { kind: 'loading' };
    const installed = library.models?.[0];
    if (installed) return { kind: 'use', model: installed };
    const assets = (library.catalog || []).filter((a) => a.default);
    const model = assets.find((a) => a.kind === 'model');
    if (!model) return { kind: 'settings' };
    const size = assets.reduce((sum, a) => sum + a.size, 0);
    return { kind: 'download', model, assets, size };
}

/** `running`, `done`, or the first thing that went wrong, for the files being fetched. */
export function downloadState(ids, jobs) {
    const mine = ids.map((id) => jobs[id]).filter(Boolean);
    const failed = mine.find((job) => job.state === 'failed');
    if (failed) return { state: 'failed', message: failed.error || t('bodyOffer.theDownloadFailed') };
    return { state: mine.some((job) => job.state === 'running') ? 'running' : 'done' };
}

/** The sample body while it is on its way, and how much of it is here. */
export function arriving(library) {
    const jobs = (library?.catalog || []).filter((a) => a.default).map((a) => a.download).filter((d) => d?.state === 'running');
    if (!jobs.length) return null;
    const sum = (key) => jobs.reduce((n, job) => n + (job[key] || 0), 0);
    return { part: Math.min(1, sum('written') / Math.max(1, sum('total'))) };
}
