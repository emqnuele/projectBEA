/** Which addresses are hers, and what happens to the others. */

/** Whether `url` is a page of the engine at `origin`. */
export function isHerPage(url, origin) {
    try {
        return Boolean(origin) && new URL(url).origin === origin;
    } catch {
        return false;
    }
}

/** Whether a link may be handed to the system. Never a file, nor another program's own scheme. */
export function goesOutside(url) {
    try {
        return ['http:', 'https:', 'mailto:'].includes(new URL(url).protocol);
    } catch {
        return false;
    }
}

/** The origin of an engine on this computer, or '' for anything else that says it is one. */
export function originOf(url) {
    try {
        const { protocol, hostname, origin } = new URL(url);
        return protocol === 'http:' && ['127.0.0.1', 'localhost', '[::1]'].includes(hostname) ? origin : '';
    } catch {
        return '';
    }
}
