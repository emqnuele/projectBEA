import { t } from '../i18n/index.js';

/** What an update is called: its version in docker, where she cannot see commits. */
export function updateId(status) {
    return status?.latest || status?.latest_version || '';
}

/** Whether the new version is worth offering, or was put off. */
export const offered = (status, dismissed) => Boolean(status?.available) && !dismissed.has(updateId(status));

// a new set every time: react only draws again for a value it has not seen
export const putOff = (dismissed, id) => new Set(dismissed).add(id);

/** What a check came to. No answer yet, or a failed one, is not an install that cannot update. */
export function checkState(status, checking) {
    if (!status) return checking ? 'checking' : 'failed';
    if (!status.supported) return 'unsupported';
    if (status.available) return 'available';
    return status.reason ? 'failed' : 'current';
}

export function updateLabel(status) {
    return t('update.update', { value: status?.command ? status.latest_version : status?.behind });
}

/**
 * What the Maintenance screen says to somebody who runs her in docker, where the
 * update is a command on the host. Null everywhere else.
 */
export function dockerUpdate(status) {
    if (!status?.command) return null;
    const { command, latest_version: latest, reason, busy } = status;
    if (busy) return { command, title: t('update.anUpdateIsRunning'), detail: t('update.sheRestartsByHerselfWhen') };
    if (!latest) return { command, title: t('update.couldNotLookForA'), detail: reason || '' };
    if (!status.available) return { command, title: t('update.sheIsUpToDate'), detail: '' };
    return {
        command,
        title: t('update.versionIsOut', { latest }),
        detail: t('update.sheRunsInDockerSo'),
    };
}
