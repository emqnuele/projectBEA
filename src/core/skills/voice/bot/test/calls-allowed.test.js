/** The owner who wants her writing only: the bot refuses every way into a call. */

const test = require('node:test');
const assert = require('node:assert/strict');

const VoiceManager = require('../classes/VoiceManager');
const joinCommand = require('../commands/voice/join');

function manager() {
    const mgr = new VoiceManager({
        user: { id: 'bot' }, channels: { cache: new Map() },
        guilds: { fetch: async () => { throw new Error('offline'); } }, on() {},
    });
    mgr.link.stop();
    return mgr;
}

const calls = (mgr, allowed) => mgr.link.dispatch(JSON.stringify({ type: 'calls', allowed }), false);

test('a brain that says no calls keeps her out of one', async () => {
    const mgr = manager();
    calls(mgr, false);

    const adapter = () => { throw new Error('she tried to join'); };
    assert.equal(await mgr.handleJoin('g', 'c', adapter), false);
    assert.equal(mgr.connections.size, 0);
});

test('whoever asks her to join is told why she does not', async () => {
    const mgr = manager();
    calls(mgr, false);
    const replies = [];

    await joinCommand.execute({
        member: { voice: { channel: { id: 'c', name: 'general' } } },
        guild: { id: 'g' },
        reply: async (message) => { replies.push(JSON.stringify(message.embeds[0])); },
    }, [], { voiceManager: mgr });

    assert.equal(replies.length, 1);
    assert.match(replies[0], /switched off/);
});

test('a brain from before the switch, or one that allows it again, lets her in', () => {
    const mgr = manager();
    assert.equal(mgr.callsAllowed, true);
    calls(mgr, false);
    calls(mgr, true);
    assert.equal(mgr.callsAllowed, true);
});
