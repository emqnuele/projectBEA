import test from 'node:test';
import assert from 'node:assert/strict';
import { LEVELS, createPace } from '../src/stage/pace.js';

const run = (pace, fps, seconds) => { for (let i = 0; i < fps * seconds; i += 1) pace.tick(1 / fps); };

test('a computer that keeps up is left at its best', () => {
    const pace = createPace();
    run(pace, 60, 20);
    assert.equal(pace.level, LEVELS[0]);
});

test('one that cannot settles for less until the page can breathe', () => {
    const pace = createPace();
    run(pace, 5, 4);
    assert.equal(pace.level, LEVELS[1]);
    run(pace, 5, 30);
    assert.equal(pace.level, LEVELS.at(-1));
});

test('a tab nobody looks at is not a slow computer', () => {
    const pace = createPace();
    for (let i = 0; i < 50; i += 1) pace.tick(2);
    assert.equal(pace.level, LEVELS[0]);
});

test('it does not go back up, which would stutter every time', () => {
    const pace = createPace();
    run(pace, 5, 4);
    const settled = pace.level;
    run(pace, 60, 30);
    assert.equal(pace.level, settled);
});
