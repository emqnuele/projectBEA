import assert from 'node:assert/strict';
import test from 'node:test';
import { brotliDecompressSync } from 'node:zlib';
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync, existsSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { compress } from '../compress.js';
import { createKept, until } from '../src/lib/kept.js';
import { sameBut } from '../src/lib/feed.js';

const says = (data, tag) => async () => ({ data, tag });
const later = () => {
    let done;
    const promise = new Promise((resolve) => { done = resolve; });
    return { promise, done };
};

test('a page opened again has what was answered last', async () => {
    const kept = createKept();
    assert.equal(kept.last('/plan'), undefined);
    await kept.ask('/plan', says({ a: 1 }, 't'));
    assert.deepEqual(kept.last('/plan'), { a: 1 });
});

test('an answer that did not change is the very same object, so nothing is drawn twice', async () => {
    const kept = createKept();
    const first = await kept.ask('/plan', says({ a: 1 }, 't'));
    const again = await kept.ask('/plan', async (tag) => {
        assert.equal(tag, 't');
        return { same: true };
    });
    assert.equal(again, first);
});

test('two askers at once share one request, and a stuck one does not hold the next', async () => {
    let now = 0;
    let calls = 0;
    const kept = createKept({ now: () => now });
    const stuck = () => { calls += 1; return new Promise(() => {}); };
    kept.ask('/status', stuck);
    kept.ask('/status', stuck);
    assert.equal(calls, 1);
    now = 6000;
    assert.equal(await kept.ask('/status', says('up')), 'up');
});

test('a write empties it, and an answer asked for before the write is not kept', async () => {
    const kept = createKept();
    await kept.ask('/people', says(['old']));
    const slow = later();
    const before = kept.ask('/plan', () => slow.promise);
    kept.forget();
    assert.equal(kept.last('/people'), undefined);
    const after = kept.ask('/plan', says('new'));
    slow.done({ data: 'old' });
    assert.equal(await before, 'old');
    assert.equal(await after, 'new');
    assert.equal(kept.last('/plan'), 'new');
});

test('a failure is not kept, and what was there before it is', async () => {
    const kept = createKept();
    await kept.ask('/plan', says('there'));
    await assert.rejects(kept.ask('/plan', async () => { throw new Error('off'); }), /off/);
    assert.equal(kept.last('/plan'), 'there');
});

test('it does not grow for ever', async () => {
    const kept = createKept();
    for (let i = 0; i < 200; i += 1) await kept.ask(`/${i}`, says(i));
    assert.equal(kept.last('/0'), undefined);
    assert.equal(kept.last('/199'), 199);
});

test('who leaves is told so, and the others still get the answer', async () => {
    const gone = new AbortController();
    const slow = later();
    const mine = until(slow.promise, gone.signal);
    gone.abort();
    await assert.rejects(mine, { name: 'AbortError' });
    slow.done('here');
    assert.equal(await until(slow.promise, new AbortController().signal), 'here');
});

test('a status in which only the clock moved is the same status', () => {
    assert.equal(sameBut('uptime', { on: true, uptime: 1 }, { on: true, uptime: 2 }), true);
    assert.equal(sameBut('uptime', { on: true, uptime: 1 }, { on: false, uptime: 1 }), false);
    assert.equal(sameBut('uptime', null, { on: true }), false);
});

test('the build leaves a compressed twin beside its text, and none beside a font', () => {
    const root = mkdtempSync(join(tmpdir(), 'bea-build-'));
    try {
        mkdirSync(join(root, 'dist/assets'), { recursive: true });
        const at = (name) => join(root, 'dist/assets', name);
        const code = 'const her = "Bea";\n'.repeat(200);
        writeFileSync(at('a.js'), code);
        writeFileSync(at('b.woff2'), code);
        const plugin = compress();
        plugin.configResolved({ root, build: { outDir: 'dist', assetsDir: 'assets' } });
        plugin.closeBundle();
        assert.equal(brotliDecompressSync(readFileSync(at('a.js.br'))).toString(), code);
        assert.ok(existsSync(at('a.js.gz')));
        assert.ok(!existsSync(at('b.woff2.br')));
    } finally {
        rmSync(root, { recursive: true });
    }
});
