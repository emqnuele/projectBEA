/**
 * What the first run knows: where a key comes from, whose it is, and what
 * language the person in front of the screen speaks. Pure, so it is tested
 * without a page.
 */

export const SERVICES = [
    {
        id: 'google', name: 'Google', price: 'Free', note: 'Needs a Google account. Free, with a limit per day.',
        page: 'https://aistudio.google.com/apikey', pageName: 'Google AI Studio',
        steps: ['Sign in with your Google account, if it asks.', 'Press “Create API key”, then copy the key it shows.'],
        prefix: 'AIza… or AQ.…', recommended: true,
    },
    {
        id: 'openrouter', name: 'OpenRouter', price: 'Pay as you go', note: 'You add a few dollars once and use them up slowly. It hears you too.',
        page: 'https://openrouter.ai/settings/keys', pageName: 'OpenRouter',
        steps: ['Create an account and add a little credit.', 'Press “Create API Key”, give it any name, then copy the key.'],
        credits: 'https://openrouter.ai/settings/credits', prefix: 'sk-or-…',
    },
    {
        id: 'groq', name: 'Groq', price: 'Free plan', note: 'Very fast. The free plan may be too small for long conversations.',
        page: 'https://console.groq.com/keys', pageName: 'Groq',
        steps: ['Create an account.', 'Press “Create API Key”, give it any name, then copy the key.'],
        credits: 'https://console.groq.com/settings/billing', prefix: 'gsk_…',
    },
    {
        id: 'openai', name: 'OpenAI', price: 'Pay as you go', note: 'Not the same as a ChatGPT subscription: it needs its own credit.',
        page: 'https://platform.openai.com/api-keys', pageName: 'OpenAI',
        steps: ['Sign in and add a little credit.', 'Press “Create new secret key”, then copy the key.'],
        credits: 'https://platform.openai.com/settings/organization/billing/overview', prefix: 'sk-…',
    },
    {
        id: 'claude', name: 'Anthropic', price: 'Pay as you go', note: 'Not the same as a Claude subscription: it needs its own credit.',
        page: 'https://console.anthropic.com/settings/keys', pageName: 'Anthropic',
        steps: ['Sign in and add a little credit.', 'Press “Create Key”, give it any name, then copy the key.'],
        credits: 'https://console.anthropic.com/settings/billing', prefix: 'sk-ant-…',
    },
];

export const serviceOf = (id) => SERVICES.find((service) => service.id === id);

// the most specific first, as the engine reads them
const PREFIXES = [['sk-or-', 'openrouter'], ['sk-ant-', 'claude'], ['gsk_', 'groq'], ['AIza', 'google'], ['AQ.', 'google'], ['sk-', 'openai']];
// shorter than any key of theirs: still being typed, or half of it was copied
const SHORTEST = 20;

/** The key without what came along with it: spaces, quotes, `NAME=`. */
export function cleanKey(text = '') {
    return text
        .trim()
        .replace(/^(?:export\s+|set\s+)?[A-Z][A-Z0-9_]*\s*=\s*/, '')
        .replace(/^["'“”‘’`\s]+|["'“”‘’`,;\s]+$/g, '')
        .replace(/^bearer\s+/i, '')
        .replace(/\s+/g, '');
}

export function keyOwner(text) {
    const key = cleanKey(text);
    return PREFIXES.find(([prefix]) => key.startsWith(prefix))?.[1] || null;
}

/** Whether what was pasted is worth trying at once. */
export const looksWhole = (text) => Boolean(keyOwner(text)) && cleanKey(text).length >= SHORTEST;

/** What to say under the box: a key is hidden, and a person has to see that something landed. */
export function keyNote(text) {
    const key = cleanKey(text);
    if (!key) return '';
    const owner = serviceOf(keyOwner(key));
    const shape = `${key.slice(0, 6)}…${key.length > 14 ? key.slice(-4) : ''}`;
    if (!owner) return `${shape} does not look like a key from any of these services.`;
    if (key.length < SHORTEST) return `${shape} looks cut short. Copy all of it.`;
    return `${shape}, a key from ${owner.name}.`;
}

/** The first language of the browser that she has been set up for. */
export function guessLanguage(preferred = [], offered = []) {
    const codes = new Set(offered.map((entry) => entry.code));
    return preferred.map((tag) => String(tag).toLowerCase().split('-')[0]).find((code) => codes.has(code)) || 'en';
}

const FIRST_WORDS = {
    en: ['Hi! Who are you?', 'What can you do?', 'Tell me something about you'],
    it: ['Ciao! Chi sei?', 'Cosa sai fare?', 'Raccontami qualcosa di te'],
    ja: ['こんにちは！あなたは誰？', '何ができるの？', '自己紹介して'],
    es: ['¡Hola! ¿Quién eres?', '¿Qué sabes hacer?', 'Cuéntame algo de ti'],
    fr: ['Salut ! Tu es qui ?', 'Tu sais faire quoi ?', 'Parle-moi de toi'],
    de: ['Hi! Wer bist du?', 'Was kannst du?', 'Erzähl mir was von dir'],
    pt: ['Oi! Quem é você?', 'O que você sabe fazer?', 'Me conta algo sobre você'],
    zh: ['你好！你是谁？', '你会做什么？', '介绍一下你自己'],
    ko: ['안녕! 넌 누구야?', '뭘 할 수 있어?', '너에 대해 얘기해 줘'],
};

const AGAIN = {
    en: ['Hi, I am back!', 'What do you remember about me?'],
    it: ['Ciao, eccomi di nuovo!', 'Cosa ti ricordi di me?'],
    ja: ['ただいま！', '私のこと、何か覚えてる？'],
    es: ['¡Hola, he vuelto!', '¿Qué recuerdas de mí?'],
    fr: ['Coucou, me revoilà !', 'Tu te souviens de quoi sur moi ?'],
    de: ['Hi, da bin ich wieder!', 'Was weißt du noch über mich?'],
    pt: ['Oi, voltei!', 'O que você lembra sobre mim?'],
    zh: ['我回来啦！', '你还记得我什么？'],
    ko: ['나 왔어!', '나에 대해 뭘 기억해?'],
};

/** Things to say to somebody you have just met, in the language chosen for her. */
export const firstWords = (language) => FIRST_WORDS[language] || FIRST_WORDS.en;

/** The same, once she has something to remember. */
export const openers = (language, memories) => (memories > 0 ? AGAIN[language] || AGAIN.en : firstWords(language));
