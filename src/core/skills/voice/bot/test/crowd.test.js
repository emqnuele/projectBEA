/**
 * Being talked over in a group, and talking over somebody on purpose.
 *
 * Between two people, somebody talking over her for a few seconds wants her to
 * stop. In a group somebody always is, and the same rule kept her inaudible.
 */

const test = require('node:test');
const assert = require('node:assert');

const VoiceManager = require('../classes/VoiceManager');

function call(people, speech = {}) {
    const members = new Map([['bot', { id: 'bot' }]]);
    for (let i = 0; i < people; i += 1) members.set(`u${i}`, { id: `u${i}`, displayName: `p${i}` });
    const gains = [];
    const sent = [];
    const mgr = Object.create(VoiceManager.prototype);
    Object.assign(mgr, {
        client: { user: { id: 'bot' }, channels: { cache: new Map([['c', { members }]]) } },
        ducking: new Set(),
        link: { send: (m) => sent.push(m) },
    });
    mgr.behave({});
    const data = { channelId: 'c', speech: { id: 'x', gain: { rampTo: (g) => gains.push(g) }, ...speech } };
    mgr.connections = new Map([['g', data]]);
    return { mgr, data, gains, sent };
}

test('one person talking over her turns her right down, a group only a little', () => {
    const alone = call(1);
    alone.mgr.act('g', 'u0', { duck: true });
    const group = call(5);
    group.mgr.act('g', 'u0', { duck: true });
    assert.ok(alone.gains[0] < 0.5);
    assert.ok(group.gains[0] > 0.5);
});

test('she is not turned down for the person she is cutting into', () => {
    const { mgr, gains } = call(1, { over: true });
    mgr.act('g', 'u0', { duck: true });
    assert.deepEqual(gains, []);
});

test('it takes longer to stop her in a group, or when she cut in on purpose', () => {
    const alone = call(1);
    assert.equal(alone.mgr.patienceOf('g', alone.data), 1);
    const group = call(4);
    assert.ok(group.mgr.patienceOf('g', group.data) > 1);
    const over = call(1, { over: true });
    assert.ok(over.mgr.patienceOf('g', over.data) > 1);
});

/** Whether somebody who keeps talking over her stops her. */
function stops(people, manners) {
    const { mgr } = call(people);
    let stopped = false;
    mgr.stopSpeaking = () => { stopped = true; };
    mgr.tellBrain = () => {};
    mgr.behave(manners);
    mgr.act('g', 'u0', { interrupt: true });
    return stopped;
}

test('in a group she finishes what she is saying, with one person she stops', () => {
    assert.equal(stops(1, {}), true);
    assert.equal(stops(3, {}), false);
});

test('when she finishes her lines is the owner\'s choice, and so is what a group is', () => {
    assert.equal(stops(5, { finish_lines: 'never' }), true);
    assert.equal(stops(1, { finish_lines: 'always' }), false);
    assert.equal(stops(3, { group_size: 4 }), true);
});

test('her manners arrive from the brain, in the middle of a call too', () => {
    const { mgr } = call(1);
    const { BrainLink } = require('../classes/BrainLink');
    new BrainLink(mgr).dispatch(JSON.stringify({ type: 'manners', finish_lines: 'always', cut_in_after_ms: 6000 }), false);
    assert.equal(mgr.finishesHerLine('g'), true);
    assert.equal(mgr.cutInAfterMs, 6000);
});

test('the brain is told who is in there', () => {
    const { mgr, sent } = call(2);
    mgr.announceCall();
    assert.deepEqual(sent[0].people, [{ id: 'u0', name: 'p0' }, { id: 'u1', name: 'p1' }]);
});
