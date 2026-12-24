/** What an update is called: its version in docker, where she cannot see commits. */
export function updateId(status) {
    return status?.latest || status?.latest_version || '';
}

/** Whether the new version is worth offering, or was put off. */
export const offered = (status, dismissed) => Boolean(status?.available) && !dismissed.has(updateId(status));

// a new set every time: react only draws again for a value it has not seen
export const putOff = (dismissed, id) => new Set(dismissed).add(id);

export function updateLabel(status) {
    return `Update · ${status?.command ? status.latest_version : status?.behind}`;
}

/**
 * What the Maintenance screen says to somebody who runs her in docker, where the
 * update is a command on the host. Null everywhere else.
 */
export function dockerUpdate(status) {
    if (!status?.command) return null;
    const { command, latest_version: latest, reason, busy } = status;
    if (busy) return { command, title: 'An update is running', detail: 'She restarts by herself when it is ready.' };
    if (!latest) return { command, title: 'Could not look for a new version', detail: reason || '' };
    if (!status.available) return { command, title: 'She is up to date', detail: '' };
    return {
        command,
        title: `Version ${latest} is out`,
        detail: 'She runs in Docker, so the update starts on the machine that runs her, in her folder. '
            + 'It keeps the prompts you edited, her settings and her memory, and goes back by itself '
            + 'if the new version does not start.',
    };
}
