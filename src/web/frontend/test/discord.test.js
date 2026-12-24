import test from 'node:test';
import assert from 'node:assert/strict';
import { discordProgress, wholeToken } from '../src/lib/discord.js';
import { whereAmI } from '../src/lib/wayfinding.js';

const TOKEN = `${'M'.repeat(26)}.GabcDe.${'x'.repeat(38)}`;

test('a token is known whole whatever was copied around it', () => {
    assert.ok(wholeToken(`  Bot ${TOKEN}\n`));
    assert.ok(!wholeToken(TOKEN.slice(0, 30)));
    assert.ok(!wholeToken('client secret'));
});

test('a download in progress says what is happening and never looks done', () => {
    const [, online, server] = discordProgress({ state: 'preparing', bot: { name: 'Bea' } });
    assert.ok(online.working && !online.done && online.note);
    assert.ok(!server.done);
});

test('many servers are counted, not listed', () => {
    const rows = discordProgress({ state: 'online', bot: { name: 'Bea' }, servers: ['a', 'b', 'c', 'd'] });
    assert.equal(rows[2].label, 'She is in a, b and 2 more');
});

test('the way back from the discord page is the abilities', () => {
    const here = whereAmI('/dashboard/skills/discord');
    assert.equal(here.up, '/dashboard/skills');
    assert.equal(whereAmI('/dashboard/companion').up, null);
});
