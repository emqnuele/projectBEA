import assert from 'node:assert/strict';
import test from 'node:test';
import { downloading } from '../src/progress.js';
import { textsFor } from '../src/texts.js';

const t = textsFor('en');

test('what is being waited for is the biggest one, not the last one to start', () => {
    const { detail, progress } = downloading({ waiting: [['soundfile', 1.1], ['torch', 119], ['av', 20], ['mlx', 79]], done: 220, total: 440 }, t);
    assert.equal(detail, '220 / 440 MB  ·  Still to come: torch (119 MB), mlx (79 MB) +2');
    assert.equal(progress, 0.5);
});

test('with everything down it says what goes on, instead of a finished download', () => {
    assert.deepEqual(downloading({ waiting: [], done: 440, total: 440 }, t), { detail: t.placing, progress: 1 });
});

test('with nothing to download there is no bar', () => {
    assert.equal(downloading({ waiting: [], done: 0, total: 0 }, t).progress, null);
    assert.equal(downloading({}, t).progress, null);
});
