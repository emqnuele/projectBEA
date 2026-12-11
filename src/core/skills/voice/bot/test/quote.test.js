const assert = require('node:assert/strict');
const test = require('node:test');
const { QUOTE_CHARS, readable, snippet } = require('../utils/quote');

const message = (content, users = {}) => ({
    content,
    mentions: {
        users: new Map(Object.entries(users).map(([id, username]) => [id, { username }])),
        members: null,
    },
});

test('the mention that called her is not part of what was said', () => {
    assert.equal(readable(message('<@1> ciao'), '1'), 'ciao');
});

test('somebody else mentioned is named rather than numbered', () => {
    assert.equal(readable(message('<@1> saluta <@!2>', { 2: 'marco' }), '1'), 'saluta @marco');
});

test('a mention nobody can name is left as it came', () => {
    assert.equal(readable(message('ciao <@9>')), 'ciao <@9>');
});

test('the server nickname wins over the account name', () => {
    const m = message('<@2>', { 2: 'marco' });
    m.mentions.members = new Map([['2', { displayName: 'Il Grande' }]]);
    assert.equal(readable(m), '@Il Grande');
});

test('a quote is one line and never too long to be accepted', () => {
    assert.equal(snippet('uno\n\ndue'), 'uno due');
    assert.equal(snippet('x'.repeat(5000)).length, QUOTE_CHARS);
});

test('a role is named, not numbered', () => {
    const m = message('<@&7> venite');
    m.mentions.roles = new Map([['7', { name: 'mod' }]]);
    assert.equal(readable(m), '@mod venite');
});

test('a role nobody can name still reads as a role', () => {
    assert.equal(readable(message('<@&7> venite')), '@a role venite');
});

test('channels and custom emoji read as words', () => {
    const m = message('vieni in <#5> <:kekw:123> <a:dance:456>');
    m.mentions.channels = new Map([['5', { name: 'generale' }]]);
    assert.equal(readable(m), 'vieni in #generale :kekw: :dance:');
});
