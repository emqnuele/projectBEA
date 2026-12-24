/** What moves only to look alive stops while nobody looks, and only then. */

import assert from 'node:assert/strict';
import { describe, it, mock } from 'node:test';

import { REST_AFTER_MS, watchForRest } from '../src/lib/rest.js';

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
