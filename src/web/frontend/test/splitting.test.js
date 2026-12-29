import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const source = (file) => readFileSync(new URL(file, import.meta.url), 'utf8');

test('every dashboard page except the way in is its own chunk', () => {
    const app = source('../src/App.jsx');
    const eager = [...app.matchAll(/^import (\w+) from '\.\/pages\//gm)].map((m) => m[1]);
    assert.deepEqual(eager, ['BootPage']);
    const pages = source('../src/pages/index.js');
    const late = [...pages.matchAll(/^export const (\w+) = page\(\(\) => import\(/gm)].map((m) => m[1]);
    assert.ok(late.length >= 10, 'the pages are loaded on demand');
    assert.doesNotMatch(pages, /^import .* from '\.\/\w+Page'/m);
});

test('a page that is still arriving shows a skeleton, not a blank', () => {
    const late = source('../src/pages/index.js').match(/ = page\(.*/g);
    // the first run is drawn over nothing, on purpose
    assert.deepEqual(late.filter((line) => !line.includes(', PageLoading)')), [" = page(() => import('./WelcomePage'));"]);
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
