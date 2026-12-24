import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { arriving } from '../src/companion/bodyOffer.js';
import { gateView, openTicket } from '../src/lib/access.js';
import { modelError } from '../src/lib/modelError.js';
import { SERVICES, cleanKey, firstWords, guessLanguage, keyNote, keyOwner, looksWhole, openers } from '../src/lib/welcome.js';

const OPENROUTER = `sk-or-v1-${'a'.repeat(40)}`;

describe('the key somebody pastes', () => {
    it('is read without what was copied along with it', () => {
        for (const pasted of [` ${OPENROUTER}\n`, `"${OPENROUTER}"`, `OPENROUTER_API_KEY=${OPENROUTER}`, `Bearer ${OPENROUTER}`]) {
            assert.equal(cleanKey(pasted), OPENROUTER);
        }
    });

    it('says whose it is, the most specific name first', () => {
        assert.deepEqual(['sk-or-1', 'sk-ant-1', 'sk-1', 'AIza1', 'gsk_1', 'ciao'].map(keyOwner),
            ['openrouter', 'claude', 'openai', 'google', 'groq', null]);
    });

    it('is tried on its own only when it is all there', () => {
        assert.equal(looksWhole(OPENROUTER), true);
        assert.equal(looksWhole('sk-or-v1-a'), false);
        assert.equal(looksWhole('my password for the bank account'), false);
    });

    it('is confirmed without being shown', () => {
        assert.match(keyNote(OPENROUTER), /a key from OpenRouter/);
        assert.ok(!keyNote(OPENROUTER).includes(OPENROUTER));
        assert.match(keyNote('sk-or-v1-a'), /cut short/);
        assert.match(keyNote('hello there everybody'), /does not look like a key/);
        assert.equal(keyNote('  '), '');
    });
});

describe('the first run', () => {
    it('every service has a page to open and steps to follow', () => {
        for (const service of SERVICES) {
            assert.ok(service.page.startsWith('https://') && service.steps.length >= 2, service.id);
        }
    });

    it('starts from the language of the browser', () => {
        const offered = [{ code: 'en' }, { code: 'it' }];
        assert.equal(guessLanguage(['it-IT', 'en'], offered), 'it');
        assert.equal(guessLanguage(['nl', 'en-GB'], offered), 'en');
        assert.equal(guessLanguage(['nl'], offered), 'en');
    });

    it('suggests what to say in the language chosen for her', () => {
        assert.match(firstWords('it')[0], /Ciao/);
        assert.deepEqual(openers('auto', 0), firstWords('en'));
        assert.notDeepEqual(openers('it', 3), firstWords('it'));
    });
});

describe('coming in from her icon', () => {
    it('reads the ticket out of the address and nothing else', () => {
        assert.equal(openTicket('#open=abc_-9'), 'abc_-9');
        assert.equal(openTicket('#open=<script>'), '');
        assert.equal(openTicket(''), '');
    });

    it('a browser with no ticket is told about the icon, not asked for a password nobody chose', () => {
        assert.equal(gateView({ ticket_required: true, setup_required: false }), 'ticket');
        assert.equal(gateView({ authenticated: true, ticket_required: false }), 'app');
    });
});

it('her body on its way says how much of it is here', () => {
    const asset = (state, written) => ({ default: true, download: { state, written, total: 100 } });
    assert.equal(arriving({ catalog: [asset('running', 50), asset('done', 100)] }).part, 0.5);
    assert.equal(arriving({ catalog: [asset('done', 100)] }), null);
    assert.equal(arriving(null), null);
});

it('a start without a key is explained with the way to give her one', () => {
    const found = modelError("ModelPoolError: No usable model for role 'mind'. Check config.models['mind'] and the matching API keys.");
    assert.equal(found.link.to, '/welcome');
});
