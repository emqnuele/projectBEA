const assert = require('node:assert/strict');
const test = require('node:test');
const { pictures, MAX_PICTURES, MAX_SIDE } = require('../utils/pictures');

const attachment = (over = {}) => ({
    name: 'a.png', contentType: 'image/png', width: 100, height: 50,
    url: 'https://cdn.discordapp.com/attachments/1/2/a.png?ex=1',
    proxyURL: 'https://media.discordapp.net/attachments/1/2/a.png?ex=1',
    ...over,
});
const message = (...items) => ({ attachments: new Map(items.map((a, i) => [String(i), a])) });

test('a small picture is passed as it is', () => {
    assert.deepEqual(pictures(message(attachment())),
        [{ url: 'https://media.discordapp.net/attachments/1/2/a.png?ex=1', name: 'a.png' }]);
});

test('a big picture is asked for already shrunk', () => {
    const [p] = pictures(message(attachment({ width: 4000, height: 2000 })));
    const url = new URL(p.url);
    assert.equal(url.searchParams.get('width'), String(MAX_SIDE));
    assert.equal(url.searchParams.get('height'), String(MAX_SIDE / 2));
    assert.equal(url.searchParams.get('ex'), '1', 'the signature stays');
});

test('only pictures, and not too many', () => {
    const pdf = attachment({ name: 'x.pdf', contentType: 'application/pdf' });
    const many = Array.from({ length: MAX_PICTURES + 2 }, () => attachment());
    assert.equal(pictures(message(pdf)).length, 0);
    assert.equal(pictures(message(...many)).length, MAX_PICTURES);
});

test('a message with no attachments has no pictures', () => {
    assert.deepEqual(pictures({}), []);
});
