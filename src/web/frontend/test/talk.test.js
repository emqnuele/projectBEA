import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { cutParts, emptyTalk, spokenText, talkReducer } from '../src/companion/talk.js';

const run = (...actions) => actions.reduce(talkReducer, emptyTalk);
const live = (event) => ({ type: 'live', event });
const writing = (text, line_id = 'l1') => live({ phase: 'writing', line_id, text, mood: 'happy' });
const said = (text, id, line_id = 'l1') => live({ phase: 'said', line_id, id, text, mood: 'happy', ts: 100, route: 'local' });
const send = (text, clientId = 'c1') => ({ type: 'send', clientId, text, ts: '2026-01-01T00:00:00Z' });
const heard = (text, client_id = 'c1', id = 'p1') => live({ phase: 'heard', id, client_id, text, ts: 100, spoken: false });
const answered = (content, line = {}, clientId = 'c1') => ({ type: 'answered', clientId, content, mood: 'happy', ...line });
const row = (id, role, content) => ({ id, role, content, timestamp: '2026-01-01T00:00:00Z', session_id: 's' });
const shown = (state) => state.items.map((i) => [i.who, i.text, i.phase]);

describe('the conversation on screen', () => {
    it('streamed words become the final line', () => {
        const state = run(writing('ei'), writing('ei ciao'), said('ei, ciao.', 7));

        assert.deepEqual(shown(state), [['her', 'ei, ciao.', 'said']]);
        assert.equal(state.items[0].rowId, 7);
    });

    it('late words never reopen a finished line', () => {
        const state = run(said('done.', 7), writing('do'));

        assert.deepEqual(shown(state), [['her', 'done.', 'said']]);
    });

    it('a withdrawn line disappears', () => {
        const state = run(writing('maybe'), live({ phase: 'dropped', line_id: 'l1' }));

        assert.deepEqual(state.items, []);
    });

    it('a reconnect shows each line once', () => {
        const state = run(
            send('ciao'), heard('ciao'), writing('ei'), said('ei.', 2),
            { type: 'history', rows: [row(1, 'user', '[user] ciao'), row(2, 'assistant', 'ei.')] },
        );

        assert.deepEqual(shown(state), [['you', 'ciao', 'said'], ['her', 'ei.', 'said']]);
    });

    it('a line history already has is not added again by the stream', () => {
        const state = run({ type: 'history', rows: [row(2, 'assistant', 'ei.')] }, writing('ei'), said('ei.', 2));

        assert.deepEqual(shown(state), [['her', 'ei.', 'said']]);
    });

    it('history keeps what has not reached it yet', () => {
        const state = run(send('ancora qui'), writing('sto'), { type: 'history', rows: [row(1, 'assistant', 'prima')] });

        assert.deepEqual(shown(state), [['her', 'prima', 'said'], ['you', 'ancora qui', 'sending'], ['her', 'sto', 'writing']]);
    });

    it('the sender\'s bubble is not doubled', () => {
        const state = run(send('ciao'), heard('ciao'));

        assert.deepEqual(shown(state), [['you', 'ciao', 'sent']]);
    });

    it('a line typed in another window appears once', () => {
        const state = run(heard('da altrove', 'zz'), heard('da altrove', 'zz'));

        assert.deepEqual(shown(state), [['you', 'da altrove', 'sent']]);
    });

    it('a cut line shows what was heard', () => {
        const state = run(said('one two three', 3), live({ phase: 'cut', line_id: 'l1', heard: 'one two' }), said('one two three', 3));

        assert.equal(state.items[0].phase, 'cut');
        assert.deepEqual(cutParts(state.items[0]), { heard: 'one two', unheard: ' three' });
    });

    it('a cut line survives being withdrawn and a history reload', () => {
        const state = run(
            writing('one two'), live({ phase: 'cut', line_id: 'l1', heard: 'one' }),
            live({ phase: 'dropped', line_id: 'l1' }),
        );
        assert.equal(state.items.length, 1);

        const reloaded = run(said('a b', 3), live({ phase: 'cut', line_id: 'l1', heard: 'a' }),
            { type: 'history', rows: [row(3, 'assistant', 'a b')] });
        assert.equal(reloaded.items[0].phase, 'cut');
    });

    it('a mute line is marked', () => {
        const state = run(said('x', 1), live({ phase: 'voiced', line_id: 'l1', voiced: false }));

        assert.equal(state.items[0].voiced, false);
    });

    it('a spoken take shows its transcript, and a take with no words goes away', () => {
        const take = { type: 'take', clientId: 'c1', ts: '' };
        const heardIt = run(take, { type: 'answered', clientId: 'c1', transcript: 'che fai', content: '' });
        assert.deepEqual(shown(heardIt).slice(0, 1), [['you', 'che fai', 'sent']]);

        const nothing = run(take, { type: 'answered', clientId: 'c1', transcript: '', content: '' });
        assert.deepEqual(nothing.items, []);
    });

    it('a turn that failed is never also called silence, whichever arrives first', () => {
        const trouble = { type: 'trouble', id: 4, message: 'no tokens left', ts: 100 };
        const answered = { type: 'answered', clientId: 'c1', content: '' };

        for (const order of [[trouble, answered], [answered, trouble]]) {
            const state = run(send('ciao'), ...order);
            assert.deepEqual(state.items.map((i) => i.kind), [undefined, 'trouble']);
        }
    });

    it('silence is said only when no line of hers arrived', () => {
        const quiet = run(send('ciao'), { type: 'answered', clientId: 'c1', content: '' });
        assert.equal(quiet.items[1].kind, 'silence');

        const asleep = run(send('ciao'), { type: 'answered', clientId: 'c1', content: '', asleep: true });
        assert.equal(asleep.items[1].kind, 'asleep');

        const spoke = run(send('ciao'), writing('ei'), { type: 'answered', clientId: 'c1', content: '' });
        assert.equal(spoke.items.length, 2);
    });

    it('a reply the stream missed is still shown, and one it carried is not doubled', () => {
        const missed = run(send('ciao'), { type: 'answered', clientId: 'c1', content: 'ei' });
        assert.deepEqual(shown(missed)[1], ['her', 'ei', 'said']);

        const carried = run(send('ciao'), said('ei', 2), answered('ei', { lineId: 'l1', rowId: 2 }));
        assert.equal(carried.items.length, 2);
    });

    it('one spoken line is one bubble, wherever its answer lands among the live messages', () => {
        const stream = [heard('ei'), writing('ei'), writing('ei.'), said('ei.', 2)];

        for (let at = 0; at <= stream.length; at += 1) {
            const order = [...stream.slice(0, at), answered('ei.', { lineId: 'l1', rowId: 2 }), ...stream.slice(at)];
            const state = run(send('ei'), ...order);
            assert.deepEqual(shown(state), [['you', 'ei', 'sent'], ['her', 'ei.', 'said']], `answer after ${at} messages`);
        }
    });

    it('a reply the stream missed is not doubled when the stream comes back and history is read', () => {
        const state = run(send('ei'), answered('ei.', { lineId: 'l1', rowId: 2 }),
            { type: 'history', rows: [row(1, 'user', '[ema] ei'), row(2, 'assistant', 'ei.')] });

        assert.deepEqual(shown(state), [['you', 'ei', 'said'], ['her', 'ei.', 'said']]);
    });

    it('a reply history already has is not added by the answer', () => {
        const state = run(send('ei'), heard('ei'),
            { type: 'history', rows: [row(1, 'user', '[ema] ei'), row(2, 'assistant', 'ei.')] },
            answered('ei.', { lineId: 'l1', rowId: 2 }));

        assert.deepEqual(shown(state), [['you', 'ei', 'said'], ['her', 'ei.', 'said']]);
    });

    it('the same words really said twice stay two lines', () => {
        const state = run(send('ei'), answered('ei.', { lineId: 'l1', rowId: 2 }), said('ei.', 2), said('ei.', 3, 'l2'));

        assert.deepEqual(shown(state).slice(1), [['her', 'ei.', 'said'], ['her', 'ei.', 'said']]);
    });

    it('a line cut after history was read is still that line', () => {
        const state = run(said('a b', 3), { type: 'history', rows: [row(3, 'assistant', 'a b')] },
            live({ phase: 'cut', line_id: 'l1', heard: 'a' }));

        assert.deepEqual(shown(state), [['her', 'a b', 'cut']]);
    });

    it('a failed message keeps its text and says why', () => {
        const state = run(send('ciao'), { type: 'failed', clientId: 'c1', message: 'The brain is not answering' });

        assert.deepEqual([state.items[0].phase, state.items[0].error], ['failed', 'The brain is not answering']);
    });

    it('an engine error is listed once', () => {
        const trouble = { type: 'trouble', id: 4, message: 'no key', ts: 100 };

        assert.equal(run(trouble, trouble).items.length, 1);
    });

    it('strips the speaker the engine writes into a row', () => {
        assert.equal(spokenText('[user] ciao'), 'ciao');
        assert.equal(spokenText('[user] (spoken): ciao'), 'ciao');
        assert.equal(spokenText('[Luca] (telegram DM, channel_id=7): hai visto?'), 'hai visto?');
        assert.equal(spokenText('[user] (boh) ciao'), '(boh) ciao');
        assert.equal(spokenText('ciao [not this]'), 'ciao [not this]');
    });
});

describe('one chat among the others', () => {
    it('what she says out loud elsewhere leaves nothing here', () => {
        const state = run(
            said('ei', 1),
            live({ phase: 'cut', line_id: 'monologue', heard: 'che silenzio' }),
            live({ phase: 'voiced', line_id: 'monologue', voiced: false }),
            live({ phase: 'dropped', line_id: 'monologue' }),
        );

        assert.deepEqual(shown(state), [['her', 'ei', 'said']]);
    });

    const rows = (from, to) => Array.from({ length: to - from + 1 }, (_, i) => row(from + i, 'user', `[user] ${from + i}`));
    const ids = (state) => state.items.map((i) => i.rowId);

    it('older lines go above, once', () => {
        const state = run({ type: 'history', rows: rows(4, 6) }, { type: 'earlier', rows: rows(2, 4) });

        assert.deepEqual(ids(state), [2, 3, 4, 5, 6]);
    });

    it('what was scrolled back to survives the next reading of history', () => {
        const state = run(
            { type: 'history', rows: rows(4, 6) }, { type: 'earlier', rows: rows(1, 3) },
            { type: 'history', rows: rows(5, 7) },
        );

        assert.deepEqual(ids(state), [1, 2, 3, 4, 5, 6, 7]);
    });

    it('lines with a hole after them are let go of', () => {
        const state = run({ type: 'history', rows: rows(1, 3) }, { type: 'history', rows: rows(9, 11) });

        assert.deepEqual(ids(state), [9, 10, 11]);
    });
});
