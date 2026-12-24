import { t } from '../i18n/index.js';

/** What the sign-in answers mean, kept apart from the screens so it can be tested. */

export const MASK = '********';

/** Which of the front doors to draw for what `/auth/session` said. */
export function gateView(session) {
    if (!session) return 'checking';
    // nobody answering is the boot screen's to explain; the first refusal brings us back
    if (session.unreachable || session.authenticated) return 'app';
    if (session.ticket_required) return 'ticket';
    return session.setup_required ? 'setup' : 'login';
}

/** The ticket her icon opened this page with, if it did. */
export function openTicket(hash) {
    return /^#open=([\w-]+)$/.exec(hash || '')?.[1] || '';
}

/** Closed until the brain says sign-in is off. */
export function signInRequired(session) {
    return session?.auth_required !== false;
}

/** Treated as reachable from elsewhere until the brain says it is not. */
export function isExposed(session) {
    return session?.exposed !== false;
}

const span = (seconds) => (seconds < 48 * 3600
    ? t('access.hours', { count: Math.round(seconds / 3600) })
    : t('access.days', { count: Math.round(seconds / 86400) }));

/** How long this browser stays signed in, as the engine reports it. */
export function sessionNote(session) {
    if (!session?.lifetime_s) return '';
    const { idle_s: idle, lifetime_s: lifetime } = session;
    return idle < lifetime
        ? t('access.sessionsEndAfterUnusedOr', { idle: span(idle), lifetime: span(lifetime) })
        : t('access.sessionsEndAfter', { lifetime: span(lifetime) });
}

export function signInProblem(error, mode) {
    if (error.status === 429) return t('access.tooManyAttempts');
    if (error.status === 401) {
        return mode === 'setup'
            ? t('access.thatSetupCodeWasNot')
            : t('access.thatUsernameAndPasswordDo');
    }
    return error.message;
}

export function maskStageUrl(url) {
    return String(url || '').replace(/#key=.*$/, '#key=••••••••');
}

/**
 * A secret is written and never read back, so the box holds only a draft:
 * `undefined` leaves what is stored alone, '' forgets it, anything else replaces it.
 */
export function secretDraft(value) {
    return value === undefined || value === MASK ? undefined : value;
}

export function typedSecret(text) {
    // erasing what was just typed is a change of mind, not an order to forget the key
    return text === '' ? undefined : text;
}

/** What a settings form sends. A secret nobody touched stays home: the engine reads an
 *  empty one as an order to forget it, and one set only in `.env` looks empty here. */
export function formPatch(settings, values, saved) {
    const secrets = new Set(settings.filter((s) => s.type === 'secret').map((s) => s.key));
    return Object.fromEntries(Object.entries(values).filter(([key, value]) =>
        value !== MASK && !(secrets.has(key) && value === saved[key])));
}
