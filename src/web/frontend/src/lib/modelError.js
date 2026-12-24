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

const KEY = { to: '/welcome', label: 'Paste a new key' };
const PROVIDER = { to: '/dashboard/settings/engine', label: 'Open Provider settings' };
const MODELS = { to: '/dashboard/settings/models', label: 'Open Models settings' };

/** The sentence the provider put inside its body, which may be cut off halfway. */
function said(body) {
    const found = /"message"\s*:\s*"((?:[^"\\]|\\.)*)"/.exec(body);
    return found ? found[1].replace(/\\(.)/g, '$1') : '';
}

function byStatus(status, model, body) {
    if (status === 402 || (status === 429 && SPENT.test(body))) {
        return { title: `${model} has no quota left`, hint: 'Free plans start again by themselves, often the next day. Otherwise add credit on their site, or use a key from another service.', link: KEY };
    }
    if (status === 429) {
        return { title: `${model} is receiving too many requests`, hint: 'Wait a moment and try again.', link: MODELS };
    }
    if (status === 401 || status === 403) {
        return { title: `${model} refused the API key`, hint: 'It may have been deleted, or copied only in part.', link: KEY };
    }
    if (status === 404) {
        return { title: `${model} was not found`, hint: 'Check the model name and the endpoint address.', link: PROVIDER };
    }
    if (status >= 500) {
        return { title: `The provider of ${model} is having trouble`, hint: 'Try again in a while, or pick another model.', link: MODELS };
    }
    return { title: `${model} rejected the request`, hint: said(body), link: PROVIDER };
}

export function modelError(message = '') {
    if (NO_MIND.test(message)) {
        return { title: 'She has no model to think with yet', hint: 'She needs a key from an AI service. It takes a minute.', link: { ...KEY, label: 'Give her a key' }, raw: message };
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
        return { title: 'The model did not answer in time', hint: 'Try again, or pick a faster model.', link: MODELS, raw: message };
    }
    if (/Client\w*Connect\w*Error/.test(message)) {
        return { title: 'The model provider cannot be reached', hint: 'Check the connection and the endpoint address.', link: PROVIDER, raw: message };
    }
    return { title: 'The model could not answer', hint: reason.slice(0, 160), link: PROVIDER, raw: message };
}

/** The same reading for a test probe, which reports the reason without its type. */
export function probeError(detail = '') {
    return STATUS.test(detail) ? modelError(`ProviderError: ${detail}`) : null;
}

/** One line for a feed: the readable title where there is one. */
export function eventLine(event) {
    return (event.category === 'error' && modelError(event.message)?.title) || event.message;
}
