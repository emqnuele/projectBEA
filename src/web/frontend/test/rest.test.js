/** What moves only to look alive stops while nobody looks, and only then. */

import assert from 'node:assert/strict';
import { describe, it, mock } from 'node:test';

import { REST_AFTER_MS, watchForRest, watchFrames } from '../src/lib/rest.js';

function page(t, focused = true) {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const win = new EventTarget();
    let now = 0;
    const attributes = new Set();
    Object.assign(win, {
        performance: { now: () => now },
        setTimeout: (...args) => setTimeout(...args),
        clearTimeout: (id) => clearTimeout(id),
        document: {
            hasFocus: () => focused,
            documentElement: { toggleAttribute: (name, on) => (on ? attributes.add(name) : attributes.delete(name)) },
        },
    });
    return {
        win,
        does: (name) => win.dispatchEvent(new Event(name)),
        waits: (ms) => { now += ms; t.mock.timers.tick(ms); },
        paused: () => attributes.has('data-resting'),
    };
}

describe('rest', () => {
    it('goes behind another window and comes back with it', (t) => {
        const p = page(t);
        const watcher = watchForRest(p.win);
        const seen = mock.fn();
        watcher.subscribe(seen);
        assert.equal(watcher.resting(), false);
        p.does('blur');
        assert.equal(watcher.resting(), true);
        assert.equal(p.paused(), true);
        p.does('focus');
        assert.equal(watcher.resting(), false);
        assert.equal(p.paused(), false);
        assert.deepEqual(seen.mock.calls.map((call) => call.arguments[0]), [true, false]);
    });

    it('waits for the hand to be still for all of the time', (t) => {
        const p = page(t);
        const watcher = watchForRest(p.win);
        p.waits(REST_AFTER_MS - 1000);
        p.does('pointermove');
        p.waits(REST_AFTER_MS - 1000);
        assert.equal(watcher.resting(), false);
        p.waits(1000);
        assert.equal(watcher.resting(), true);
        p.does('keydown');
        assert.equal(watcher.resting(), false);
    });

    it('starts at rest when it is opened behind something', (t) => {
        const p = page(t, false);
        assert.equal(watchForRest(p.win).resting(), true);
        assert.equal(p.paused(), true);
        // a mouse over it is somebody looking, focus or not
        p.does('pointermove');
        assert.equal(p.paused(), false);
    });

    it('stops telling who left', (t) => {
        const p = page(t);
        const watcher = watchForRest(p.win);
        const seen = mock.fn();
        watcher.subscribe(seen)();
        p.does('blur');
        assert.equal(seen.mock.callCount(), 0);
    });
});

function screen(frameMs, { slow } = {}) {
    const stored = new Map(slow ? [['bea.slow', '1']] : []);
    const later = [];
    let now = 0;
    const frames = [];
    return {
        win: {
            sessionStorage: { getItem: (k) => stored.get(k) ?? null, setItem: (k, v) => stored.set(k, v) },
            setTimeout: (run) => later.push(run),
            requestAnimationFrame: (run) => frames.push(run),
        },
        run(count) {
            later.splice(0).forEach((go) => go());
            for (let i = 0; i < count; i += 1) { now += frameMs; frames.splice(0).forEach((go) => go(now)); }
        },
        stored,
    };
}

it('a computer that cannot keep up stops what moves only to look alive, and remembers it', () => {
    const { win, run, stored } = screen(50);
    let stopped = 0;
    watchFrames(win, { resting: () => false, restForGood: () => { stopped += 1; } });
    run(20);
    assert.equal(stopped, 0, 'one bad moment is not enough');
    run(20);
    assert.equal(stopped, 1);
    assert.equal(stored.get('bea.slow'), '1');
    watchFrames(screen(50, { slow: true }).win, { resting: () => false, restForGood: () => { stopped += 1; } });
    assert.equal(stopped, 2);
});

it('one that keeps up goes on moving, and frames nobody sees prove nothing', () => {
    let stopped = 0;
    const quick = screen(16);
    watchFrames(quick.win, { resting: () => false, restForGood: () => { stopped += 1; } });
    quick.run(100);
    const hidden = screen(500);
    watchFrames(hidden.win, { resting: () => true, restForGood: () => { stopped += 1; } });
    hidden.run(100);
    assert.equal(stopped, 0);
});
