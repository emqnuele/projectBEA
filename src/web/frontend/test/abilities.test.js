import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { readiness } from '../src/companion/readiness.js';
import { grouped, presetChanges } from '../src/lib/abilities.js';

const on = { enabled: true };
const off = { enabled: false };

describe('the abilities page', () => {
    it('puts her voice first, and leaves out what the engine does not have', () => {
        const groups = grouped({ dream: on, discord: off, speak: on });

        assert.deepEqual(groups.map((g) => g.title), ['Where she talks', 'What she remembers']);
        assert.deepEqual(groups[0].entries.map(([key]) => key), ['speak', 'discord']);
    });

    it('shows an ability it has never heard of', () => {
        const [group] = grouped({ juggling: on });

        assert.deepEqual(group.entries, [['juggling', on]]);
    });

    it('a preset only announces what would actually change', () => {
        const preset = { on: ['discord', 'minecraft'], off: ['twitch', 'donations'] };
        const skills = { discord: on, minecraft: off, twitch: on, donations: off };

        assert.deepEqual(presetChanges(preset, skills), { on: ['minecraft'], off: ['twitch'] });
    });
});

describe('the companion page without a voice', () => {
    it('does not ask for a voice that was turned off', () => {
        const ids = (voiceOff) => readiness({ voiceOff }).map((row) => row.id);

        assert.ok(ids(false).includes('voice'));
        assert.ok(!ids(true).includes('voice'));
    });
});
