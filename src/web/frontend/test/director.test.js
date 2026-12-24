import assert from 'node:assert/strict';
import test from 'node:test';
import { sceneRows, stakes, withScene } from '../src/lib/director.js';

test('with no scene chosen every box is empty', () => {
    assert.deepEqual(sceneRows([], ['Game', 'Private']).map((r) => r.chosen), [false, false]);
});

test('a scene chosen in another case is ticked, as the engine reads it', () => {
    assert.deepEqual(sceneRows(['game '], ['Game']), [{ name: 'Game', chosen: true, missing: false }]);
    assert.deepEqual(withScene(['game '], 'Game', false), []);
});

test('a chosen scene OBS does not have stays in sight, to be taken away', () => {
    assert.deepEqual(sceneRows(['Old'], ['Game']).at(-1), { name: 'Old', chosen: true, missing: true });
    assert.equal(sceneRows(['Old'], undefined).length, 1);
});

test('a scene with a comma in its name stays one scene', () => {
    assert.deepEqual(withScene(['BRB'], 'Me, talking', true), ['BRB', 'Me, talking']);
});

test('the stakes say the whole pot and what is on the winner', () => {
    const payout = {
        outcome_id: 'b', points: 1500,
        outcomes: [{ id: 'a', points: 500, people: 3 }, { id: 'b', points: 1000, people: 1 }],
    };
    assert.equal(stakes(payout), '1,500 points at stake, 1,000 of them on this outcome from 1 person.');
});

test('points nobody has read yet are not called zero', () => {
    assert.match(stakes({ points: null, outcomes: [] }), /has not said yet/);
});
