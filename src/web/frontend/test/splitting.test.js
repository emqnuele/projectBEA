import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const source = (file) => readFileSync(new URL(file, import.meta.url), 'utf8');

test('every dashboard page except the way in is its own chunk', () => {
    const app = source('../src/App.jsx');
    const eager = [...app.matchAll(/^import (\w+) from '\.\/pages\//gm)].map((m) => m[1]);
    assert.deepEqual(eager, ['BootPage']);
    const lazy = [...app.matchAll(/^const (\w+) = lazy\(/gm)].map((m) => m[1]);
    assert.ok(lazy.length >= 10, 'the pages are loaded on demand');
});

test('a page that is still arriving shows a skeleton, not a blank', () => {
    assert.match(source('../src/layouts/AppShell.jsx'), /<Suspense fallback=\{<PageLoading \/>\}>/);
});

test('framer animations honour the reduced-motion setting', () => {
    assert.match(source('../src/main.jsx'), /<MotionConfig reducedMotion="user">/);
});

test('looping icon states are css keyframes, not per-frame javascript', () => {
    const effects = source('../src/components/motion/effects.jsx');
    const start = effects.indexOf('export function AnimatedIcon');
    const body = effects.slice(start, effects.indexOf('/** A ring that fills'));
    assert.doesNotMatch(body, /repeat: Infinity/);
    const css = source('../src/index.css');
    for (const state of ['spin', 'pulse', 'bounce', 'breathe']) {
        assert.match(css, new RegExp(`\\.icon-${state}\\s*\\{`));
    }
});
