import test from 'node:test';
import assert from 'node:assert/strict';

import { api, ApiError, whenSignedOut } from '../src/api.js';
import {
    MASK, formPatch, gateView, isExposed, maskStageUrl, secretDraft, sessionNote, signInProblem, signInRequired,
    typedSecret,
} from '../src/lib/access.js';

function answering(status, body, headers = {}) {
    const calls = [];
    globalThis.fetch = async (url, options) => {
        calls.push({ url, ...options });
        return new Response(JSON.stringify(body), { status, headers });
    };
    return calls;
}

async function signOuts(run) {
    let count = 0;
    const stop = whenSignedOut(() => { count += 1; });
    try {
        await run();
    } finally {
        stop();
    }
    return count;
}

test('a refused request signs the dashboard out', async () => {
    answering(401, { detail: 'This needs sign-in' });
    assert.equal(await signOuts(() => assert.rejects(api.config(), ApiError)), 1);
});

test('a refused upload signs the dashboard out', async () => {
    answering(401, { detail: 'This needs sign-in' });
    const upload = () => assert.rejects(api.libraryUpload('models', { name: 'a.vrm' }), ApiError);
    assert.equal(await signOuts(upload), 1);
});

test('a wrong password does not count as being signed out', async () => {
    answering(401, { detail: 'Sign-in failed.' });
    assert.equal(await signOuts(() => assert.rejects(api.login('me', 'nope'))), 0);
    assert.equal(await signOuts(() => assert.rejects(api.setupOwner({ username: 'me', password: 'nope' }))), 0);
});

test('a forbidden request keeps the session', async () => {
    answering(403, { detail: 'Type your password to update her.' });
    assert.equal(await signOuts(() => assert.rejects(api.startUpdate('wrong'))), 0);
});

test('a throttled sign in says how long to wait', async () => {
    answering(429, { detail: 'Sign-in failed.' }, { 'Retry-After': '30' });
    await assert.rejects(api.login('me', 'nope'), (e) => e.status === 429 && e.retryAfter === 30);
});

test('every write carries the request header', async () => {
    const calls = answering(200, {});
    await api.login('me', 'pw');
    await api.logout();
    await api.libraryUpload('models', { name: 'a.vrm' });
    assert.deepEqual(calls.map((c) => c.headers['X-Bea-Request']), ['1', '1', '1']);
});

test('the update password is sent only when there is one', async () => {
    const calls = answering(202, {});
    await api.startUpdate('');
    await api.startUpdate('secret words');
    await api.resolveReview('soul', 'mine', 'secret words');
    assert.equal(calls[0].body, undefined);
    assert.deepEqual(JSON.parse(calls[1].body), { password: 'secret words' });
    assert.deepEqual(JSON.parse(calls[2].body), { choice: 'mine', password: 'secret words' });
});

test('the gate picks the screen the session calls for', () => {
    assert.equal(gateView(null), 'checking');
    assert.equal(gateView({ unreachable: true }), 'app');
    assert.equal(gateView({ auth_required: false, authenticated: true }), 'app');
    assert.equal(gateView({ auth_required: true, authenticated: false, setup_required: true }), 'setup');
    assert.equal(gateView({ auth_required: true, authenticated: false }), 'login');
});

test('sign in counts as required until the brain says otherwise', () => {
    assert.equal(signInRequired(null), true);
    assert.equal(signInRequired({ unreachable: true }), true);
    assert.equal(signInRequired({ auth_required: false }), false);
});

test('the brain counts as exposed until it says otherwise', () => {
    assert.equal(isExposed(null), true);
    assert.equal(isExposed({ auth_required: true }), true);
    assert.equal(isExposed({ exposed: false }), false);
});

test('signing in sends the name with the password', async () => {
    const calls = answering(200, {});
    await api.login('me', 'pw');
    assert.deepEqual(JSON.parse(calls[0].body), { username: 'me', password: 'pw' });
});

test('a failed sign in is explained for the screen it happened on', () => {
    assert.match(signInProblem({ status: 401 }, 'setup'), /setup code/);
    assert.match(signInProblem({ status: 401 }, 'login'), /password/);
    assert.equal(signInProblem({ status: 422, message: 'Use at least 12 characters.' }, 'setup'),
        'Use at least 12 characters.');
});

test('the stage key is not shown on screen', () => {
    assert.equal(maskStageUrl('https://bea.example/stage#key=abc123'),
        'https://bea.example/stage#key=••••••••');
});

test('erasing a typed secret keeps the stored one', () => {
    assert.equal(typedSecret(''), undefined);
    assert.equal(typedSecret('sk-new'), 'sk-new');
    assert.equal(secretDraft(MASK), undefined);
    assert.equal(secretDraft(''), '');
    // an untouched field never reaches the save at all
    assert.equal(JSON.stringify({ groq_key: typedSecret('') }), '{}');
});

test('a session note names both limits when they differ', () => {
    assert.equal(sessionNote({ idle_s: 43200, lifetime_s: 604800 }), 'Sessions end after 12 hours unused, or 7 days.');
});

test('a session note names one limit when they are the same', () => {
    assert.equal(sessionNote({ idle_s: 2592000, lifetime_s: 2592000 }), 'Sessions end after 30 days.');
    assert.equal(sessionNote(undefined), '');
});

test('saving a form leaves alone a secret nobody touched', () => {
    const settings = [{ key: 'scenes', type: 'list' }, { key: 'token', type: 'secret' }];
    const sent = (value, saved) => formPatch(settings, { scenes: ['BRB'], token: value }, { scenes: [], token: saved });
    assert.deepEqual(sent('', ''), { scenes: ['BRB'] });
    assert.deepEqual(sent(MASK, MASK), { scenes: ['BRB'] });
    assert.equal(sent('new', '').token, 'new');
    assert.equal(sent('', MASK).token, '');
});
