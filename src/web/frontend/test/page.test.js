import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import { inlinable } from '../inlining.js';

const read = (name) => readFileSync(new URL(`../${name}`, import.meta.url), 'utf8');
const PAGES = ['index.html', 'stage.html'];

test('the pages have no inline script', () => {
    for (const page of PAGES) {
        for (const [, attributes, body] of read(page).matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/g)) {
            assert.match(attributes, /\bsrc=/, `${page} runs a script the policy would block`);
            assert.equal(body.trim(), '', page);
        }
        assert.doesNotMatch(read(page), /\son[a-z]+=/i, `${page} has an inline handler`);
    }
});

test('the pages load nothing from another host', () => {
    for (const page of [...PAGES, 'src/index.css', 'src/stage/stage.css']) {
        assert.doesNotMatch(read(page), /(?:href|src)=["']https?:|url\(["']?https?:|@import\s+["']https?:/, page);
    }
});

test('a font is never folded into the stylesheet', () => {
    assert.equal(inlinable('files/inter-greek.woff2'), false);
    assert.equal(inlinable('files/mono.WOFF'), false);
    assert.equal(inlinable('assets/small.svg'), undefined);
});
