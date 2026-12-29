import { afterEach, describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { CODES, FALLBACK, LANGUAGES, chooseLanguage, language, listed, load, pickLanguage, subscribe, t, tryLanguage } from '../src/i18n/index.js';
import { moodText, optionText, said, sectionText } from '../src/i18n/engine.js';
import { pieces } from '../src/i18n/pieces.js';

const SRC = fileURLToPath(new URL('../src/', import.meta.url));
const isPlural = (text) => typeof text?.other === 'string';

/** Every text of a language by its key, a plural counting as one. */
function texts(tree, path = []) {
    return Object.entries(tree).flatMap(([key, value]) => (typeof value === 'string' || isPlural(value)
        ? [[[...path, key].join('.'), value]]
        : texts(value, [...path, key])));
}

const english = new Map(texts(LANGUAGES[FALLBACK]));

// a screen downloads the one language it is in: here they are all wanted
await Promise.all(CODES.map(load));
const others = Object.entries(LANGUAGES).filter(([code]) => code !== FALLBACK);
const placeholders = (text) => new Set([...text.matchAll(/\{\w+\}|<\/?\w+>/g)].map(([found]) => found));

const sources = readdirSync(SRC, { recursive: true })
    .filter((file) => /\.jsx?$/.test(file))
    .map((file) => [file, readFileSync(join(SRC, file), 'utf8')]);

describe('the language files', () => {
    it('there is one for every file of the folder', () => {
        const files = readdirSync(join(SRC, 'i18n')).filter((file) => file.endsWith('.json'));
        assert.deepEqual(files.map((file) => file.replace('.json', '')).sort(), [...CODES].sort());
    });

    for (const [code, tree] of others) {
        // what the engine sends is translated beside the interface, and has no english here
        const { engine, ...ours } = tree;
        const mine = new Map(texts(ours));

        it(`${code} has every text there is in English, and no other`, () => {
            assert.ok(engine);
            assert.deepEqual([...english.keys()].filter((key) => !mine.has(key)), []);
            assert.deepEqual([...mine.keys()].filter((key) => !english.has(key)), []);
        });

        it(`${code} fills in nothing English does not give it, and keeps every link`, () => {
            const wrong = [...mine].filter(([key, text]) => {
                const given = placeholders(JSON.stringify(english.get(key)));
                const used = placeholders(JSON.stringify(text));
                return [...used].some((name) => !given.has(name))
                    || [...given].some((name) => name.startsWith('<') && !used.has(name));
            });
            assert.deepEqual(wrong, []);
        });
    }

    it('every text a screen asks for exists', () => {
        const missing = sources.flatMap(([file, code]) => [
            ...code.matchAll(/\bt\('([^']+)'/g), ...code.matchAll(/<Rich\b[^>]*?\bid="([^"]+)"/g),
        ].filter(([, key]) => !english.has(key)).map(([, key]) => `${file}: ${key}`));
        assert.deepEqual(missing, []);
    });
});

describe('the language of the interface', () => {
    afterEach(() => { tryLanguage(''); chooseLanguage('en'); });

    it('is the one chosen for her, and English when that one has no texts', () => {
        assert.equal(pickLanguage('it', ['en-US']), 'it');
        assert.equal(pickLanguage('ja', ['it-IT']), 'ja');
        assert.equal(pickLanguage('ru', ['it-IT']), 'en');
    });

    it('is the one of the browser while none is chosen', () => {
        assert.equal(pickLanguage('auto', ['ru', 'zh-CN', 'it-IT']), 'zh');
        assert.equal(pickLanguage('', ['ru']), 'en');
    });

    it('changes at once, and tells whoever is drawing', () => {
        let told = 0;
        const stop = subscribe(() => { told += 1; });
        chooseLanguage('it');
        assert.equal(t('common.settings'), 'Impostazioni');
        chooseLanguage('it');
        stop();
        assert.equal(told, 1);
    });

    it('goes back to the chosen one when a language was only being tried', () => {
        tryLanguage('it');
        assert.equal(language(), 'it');
        tryLanguage('');
        assert.equal(language(), 'en');
    });

    it('counts one thing and many', () => {
        assert.equal(t('sidebar.messages', { count: 1 }), '1 message');
        assert.equal(t('sidebar.messages', { count: 3 }), '3 messages');
        chooseLanguage('it');
        assert.equal(t('sidebar.messages', { count: 1 }), '1 messaggio');
    });

    it('counts in every language, whatever plurals it has', () => {
        for (const code of CODES) {
            chooseLanguage(code);
            for (const count of [0, 1, 2, 5, 1000000]) {
                assert.match(t('sidebar.messages', { count }), new RegExp(`${count}`), code);
            }
        }
    });

    it('lists things the way the language does', () => {
        assert.equal(listed(['a', 'b', 'c']), 'a, b and c');
        chooseLanguage('it');
        assert.equal(listed(['a', 'b', 'c']), 'a, b e c');
    });

    it('a sentence is split where a tag goes', () => {
        assert.deepEqual(pieces('Open <b>Bot</b>, then come back'),
            [{ text: 'Open ' }, { tag: 'b', text: 'Bot' }, { text: ', then come back' }]);
    });
});

describe('what the engine sends', () => {
    afterEach(() => chooseLanguage('en'));
    const section = {
        key: 'telegram', label: 'Telegram', blurb: 'Groups.',
        settings: [{ key: 'enabled', label: 'On', help: '' }, { key: 'brand_new', label: 'Brand new', help: 'Just added.' }],
    };

    it('stays as it came in English', () => {
        assert.deepEqual(sectionText(section), section);
        assert.equal(said('She needs a name.'), 'She needs a name.');
        assert.equal(optionText('never'), 'never');
    });

    it('is translated by name, and a setting nobody translated yet stays in English', () => {
        chooseLanguage('it');
        const { settings } = sectionText(section);
        assert.equal(settings[0].label, 'Attivo');
        assert.equal(settings[1].label, 'Brand new');
        assert.equal(optionText('never'), 'mai');
        assert.equal(moodText('happy'), 'felice');
        assert.equal(moodText('smug'), 'smug');
    });

    it('keeps the words that change inside a sentence', () => {
        chooseLanguage('it');
        assert.equal(said('Groq does not know this key. Copy it again from their page, all of it.'),
            'Groq non riconosce questa chiave. Copiala di nuovo dalla loro pagina, tutta intera.');
        assert.equal(said('something nobody wrote down'), 'something nobody wrote down');
    });
});
