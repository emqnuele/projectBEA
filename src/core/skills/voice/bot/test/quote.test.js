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
