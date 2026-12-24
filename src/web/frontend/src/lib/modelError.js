import { t } from '../i18n/index.js';

/**
 * What a model failure means, in words the owner can act on.
 *
 * The engine reports it with the provider's own body, which is right for a log
 * and unreadable in a conversation. The raw line always travels with the answer,
 * so nothing is hidden. Pure: a message in, a sentence out, or null when the
 * line is not about the model.
 */

const FAILURE = /(?:ProviderError|ProviderStalled|ClientConnector\w*Error|ClientConnectionError):\s*(.*)$/s;
// every model of a role failed: the last one's answer is the reason
const POOL = /ModelPoolError:.*?Last error:\s*(.*)$/s;
const NO_MIND = /No usable model for role/;
const STATUS = /^(.*?):\s*HTTP (\d{3}):\s*(.*)$/s;
const SPENT = /quota|allocation|exhausted|insufficient|credit|billing|balance/i;

const KEY = { to: '/welcome', get label() { return t('modelError.pasteANewKey'); } };
const PROVIDER = { to: '/dashboard/settings/engine', get label() { return t('modelError.openProviderSettings'); } };
const MODELS = { to: '/dashboard/settings/models', get label() { return t('modelError.openModelsSettings'); } };

/** The sentence the provider put inside its body, which may be cut off halfway. */
function said(body) {
    const found = /"message"\s*:\s*"((?:[^"\\]|\\.)*)"/.exec(body);
    return found ? found[1].replace(/\\(.)/g, '$1') : '';
}

function byStatus(status, model, body) {
    if (status === 402 || (status === 429 && SPENT.test(body))) {
        return { title: t('modelError.hasNoQuotaLeft', { model }), hint: t('modelError.freePlansStartAgainBy'), link: KEY };
    }
    if (status === 429) {
        return { title: t('modelError.isReceivingTooManyRequests', { model }), hint: t('modelError.waitAMomentAndTry'), link: MODELS };
    }
    if (status === 401 || status === 403) {
        return { title: t('modelError.refusedTheApiKey', { model }), hint: t('modelError.itMayHaveBeenDeleted'), link: KEY };
    }
    if (status === 404) {
        return { title: t('modelError.wasNotFound', { model }), hint: t('modelError.checkTheModelNameAnd'), link: PROVIDER };
    }
    if (status >= 500) {
        return { title: t('modelError.theProviderOfIsHaving', { model }), hint: t('modelError.tryAgainInAWhile'), link: MODELS };
    }
    return { title: t('modelError.rejectedTheRequest', { model }), hint: said(body), link: PROVIDER };
}

export function modelError(message = '') {
    if (NO_MIND.test(message)) {
        return { title: t('modelError.sheHasNoModelTo'), hint: t('modelError.sheNeedsAKeyFrom'), link: { ...KEY, label: t('modelError.giveHerAKey') }, raw: message };
    }
    const failure = POOL.exec(message) || FAILURE.exec(message);
    if (!failure) return null;
    const reason = failure[1];
    const answered = STATUS.exec(reason);
    if (answered) {
        const [, model, status, body] = answered;
        return { ...byStatus(Number(status), model, body), raw: message };
    }
    if (/ProviderStalled/.test(message)) {
        return { title: t('modelError.theModelDidNotAnswer'), hint: t('modelError.tryAgainOrPickA'), link: MODELS, raw: message };
    }
    if (/Client\w*Connect\w*Error/.test(message)) {
        return { title: t('modelError.theModelProviderCannotBe'), hint: t('modelError.checkTheConnectionAndThe'), link: PROVIDER, raw: message };
    }
    return { title: t('modelError.theModelCouldNotAnswer'), hint: reason.slice(0, 160), link: PROVIDER, raw: message };
}

/** The same reading for a test probe, which reports the reason without its type. */
export function probeError(detail = '') {
    return STATUS.test(detail) ? modelError(`ProviderError: ${detail}`) : null;
}

/** One line for a feed: the readable title where there is one. */
export function eventLine(event) {
    return (event.category === 'error' && modelError(event.message)?.title) || event.message;
}
