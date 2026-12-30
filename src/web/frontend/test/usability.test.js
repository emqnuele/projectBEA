import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { describe, it } from 'node:test';

import { savedItems, transcriptText } from '../src/companion/saved.js';
import { countByFilter, filterEvents } from '../src/lib/activity.js';
import { dayLabel, titleOfDay } from '../src/lib/days.js';
import { applyChanges, changes, draft, onSaveKey } from '../src/lib/draft.js';
import { mergeBatch } from '../src/lib/feed.js';
import { pollWhileVisible } from '../src/lib/poll.js';
import { pageTitle } from '../src/lib/title.js';

const events = [
    { category: 'error', source: 'tts', message: 'no voice' },
    { category: 'output', source: 'mind', message: 'hello Marco' },
    { category: 'input', source: 'attention', message: 'hello' },
];

describe('the live feed', () => {
    it('puts a whole batch on top, newest first, within the limit', () => {
        assert.deepEqual(mergeBatch([1], [2, 3], 10), [3, 2, 1]);
        assert.deepEqual(mergeBatch([1], [2, 3], 2), [3, 2]);
    });

    it('keeps the same list when nothing arrived', () => {
        const list = [1];
        assert.equal(mergeBatch(list, [], 10), list);
    });

    it('filters held lines by chip and by words', () => {
        assert.deepEqual(filterEvents(events, ['attention'], ''), events.slice(0, 2));
        assert.deepEqual(filterEvents(events, [], 'MARCO'), [events[1]]);
        assert.deepEqual(filterEvents(events, ['error'], 'voice'), []);
    });

    it('counts the lines behind each chip', () => {
        const counts = countByFilter(events);
        assert.equal(counts.error, 1);
        assert.equal(counts.input, 0);
        assert.equal(counts.attention, 1);
        assert.equal(counts.tool, 0);
    });
});

describe('polling a tab', () => {
    const tab = () => {
        const listeners = new Set();
        return {
            hidden: false,
            addEventListener: (_type, fn) => listeners.add(fn),
            removeEventListener: (_type, fn) => listeners.delete(fn),
            show(visible) { this.hidden = !visible; listeners.forEach((fn) => fn()); },
        };
    };

    it('stops while hidden and reads at once on the way back', (t) => {
        t.mock.timers.enable({ apis: ['setInterval', 'Date'] });
        const doc = tab();
        let reads = 0;
        const stop = pollWhileVisible(() => { reads += 1; }, 1000, { doc });
        t.mock.timers.tick(1000);
        assert.equal(reads, 1);
        doc.show(false);
        t.mock.timers.tick(5000);
        assert.equal(reads, 1);
        doc.show(true);
        assert.equal(reads, 2);
        stop();
        t.mock.timers.tick(5000);
        assert.equal(reads, 2);
    });

    it('slows down instead when a hidden rate is given', (t) => {
        t.mock.timers.enable({ apis: ['setInterval', 'Date'] });
        const doc = tab();
        doc.hidden = true;
        let reads = 0;
        const stop = pollWhileVisible(() => { reads += 1; }, 1000, { hiddenEvery: 10_000, doc });
        for (let second = 0; second < 30; second += 1) t.mock.timers.tick(1000);
        assert.equal(reads, 3);
        stop();
    });
});

describe('unsaved settings', () => {
    const saved = { voice: 'a', skills: { twitch: { enabled: false, channel: '' } }, list: [1] };

    it('holds only what changed', () => {
        const edited = { voice: 'a', skills: { twitch: { enabled: false, channel: 'bea' } }, list: [1, 2] };
        assert.deepEqual(changes(saved, edited), [
            { path: ['skills', 'twitch', 'channel'], value: 'bea' },
            { path: ['list'], value: [1, 2] },
        ]);
    });

    it('goes back over a newer config without undoing what was saved elsewhere', () => {
        const patch = changes(saved, { ...saved, voice: 'b' });
        const fresh = { ...saved, skills: { twitch: { enabled: true, channel: '' } } };
        const merged = applyChanges(fresh, patch);
        assert.equal(merged.voice, 'b');
        assert.equal(merged.skills.twitch.enabled, true);
        assert.equal(fresh.voice, 'a');
    });

    it('removes a key that was removed', () => {
        assert.deepEqual(applyChanges({ a: 1, b: 2 }, changes({ a: 1, b: 2 }, { a: 1 })), { a: 1 });
    });

    it('tells whoever listens when something starts or stops waiting', () => {
        let told = 0;
        const stop = draft.subscribe(() => { told += 1; });
        draft.keep([{ path: ['voice'], value: 'b' }]);
        assert.equal(draft.pending(), true);
        draft.keep([]);
        assert.equal(draft.pending(), false);
        assert.equal(told, 2);
        stop();
    });

    it('saves on ctrl s and cmd s, and never opens the browser dialog', () => {
        const press = (event, save) => {
            let prevented = false;
            onSaveKey({ preventDefault: () => { prevented = true; }, ...event }, save);
            return prevented;
        };
        let saves = 0;
        const save = () => { saves += 1; };
        assert.equal(press({ ctrlKey: true, key: 's' }, save), true);
        assert.equal(press({ metaKey: true, key: 'S' }, save), true);
        assert.equal(saves, 2);
        assert.equal(press({ ctrlKey: true, key: 's' }, null), true);
        assert.equal(press({ key: 's' }, save), false);
        assert.equal(press({ ctrlKey: true, key: 'a' }, save), false);
        assert.equal(saves, 2);
    });
});

describe('days', () => {
    const now = new Date(2026, 2, 30, 0, 30);

    it('names today and yesterday by the calendar, not by 24 hours', () => {
        assert.equal(dayLabel(new Date(2026, 2, 30, 0, 10).toISOString(), now), 'Today');
        assert.equal(dayLabel(new Date(2026, 2, 29, 23, 50).getTime() / 1000, now), 'Yesterday');
    });

    it('says nothing for a missing date', () => {
        assert.equal(dayLabel('', now), '');
        assert.equal(dayLabel('soon', now), '');
    });

    it('goes by the name she gave it, or by when it was', () => {
        const started = Date.now() / 1000;
        assert.equal(titleOfDay({ title: ' The dragon ', active: true, started_at: started }), 'The dragon');
        assert.equal(titleOfDay({ title: '', active: true, started_at: started }), 'Today so far');
        assert.equal(titleOfDay({ title: '', active: false, started_at: started }), 'Today');
    });
});

describe('the tab', () => {
    it('names the page and marks what she is doing', () => {
        assert.equal(pageTitle('Memory', 'listening', 'Bea'), 'Memory · Bea');
        assert.equal(pageTitle('Memory', 'speaking', 'Bea'), '● Memory · Bea');
        assert.equal(pageTitle('Memory', 'speaking', 'Bea', true), '⚠ Memory · Bea');
    });
});

describe('copying a conversation', () => {
    it('writes one named line for each message', () => {
        const items = savedItems([
            { id: 1, role: 'user', content: 'hi', timestamp: 1 },
            { id: 2, role: 'assistant', content: 'hello', timestamp: 2 },
        ]);
        assert.equal(transcriptText(items, 'Bea'), 'You: hi\nBea: hello');
    });

    it('names everybody who wrote on a day, not only the owner', () => {
        const items = savedItems([
            { id: 1, role: 'user', name: 'Luca', content: '[Luca] hi', timestamp: 1 },
            { id: 2, role: 'user', name: 'user', content: '[user] hey', timestamp: 2 },
        ]);
        assert.equal(transcriptText(items, 'Bea'), 'Luca: hi\nYou: hey');
    });
});

describe('the top bar', () => {
    const source = (file) => readFileSync(new URL(`../src/components/${file}`, import.meta.url), 'utf8');

    it('fits its controls to its own width, never to the window', () => {
        assert.match(source('TopBar.jsx'), /@container\/bar/);
        for (const file of ['TopBar.jsx', 'maintenance/UpdatePill.jsx']) {
            // beside the open sidebar the window is 280px wider than the bar: a window
            // breakpoint that shows or hides something there runs it over the title
            const byWindow = source(file).match(/(?<![\w/@-])(?:max-)?(?:sm|md|lg|xl|2xl):(?:hidden|block|inline|inline-flex|grid|flex|w-\d+)\b/g) || [];
            // the menu button goes when the sidebar comes, and that one is the window's to say
            assert.deepEqual(byWindow, file === 'TopBar.jsx' ? ['lg:hidden'] : []);
        }
    });
});
