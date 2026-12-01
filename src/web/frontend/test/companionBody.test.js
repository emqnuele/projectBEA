import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { bodyFor, needsReload } from '../src/stage/choice.js';

const OBS_PNG = { avatar_backend: 'png', png_render: 'obs', has_model: false, companion_body: 'png', model_id: '' };

describe('which body the page draws', () => {
    it('the companion view picks the body the engine names', () => {
        assert.equal(bodyFor(OBS_PNG, 'companion'), 'png');
        assert.equal(bodyFor({ ...OBS_PNG, companion_body: 'model' }, 'companion'), 'model');
        assert.equal(bodyFor({ ...OBS_PNG, companion_body: 'none' }, 'companion'), null);
        assert.equal(bodyFor({}, 'companion'), null);
    });

    it('the OBS view draws what it always did', () => {
        assert.equal(bodyFor(OBS_PNG, null), null);
        assert.equal(bodyFor({ ...OBS_PNG, png_render: 'stage' }, null), 'png');
        assert.equal(bodyFor({ avatar_backend: 'model', has_model: true }, null), 'model');
        assert.equal(bodyFor({ avatar_backend: 'model', has_model: false }, null), null);
    });

    it('reloads when the body changes, not for a new look', () => {
        const model = { ...OBS_PNG, companion_body: 'model', model_id: 'a' };
        assert.equal(needsReload(OBS_PNG, model, 'companion', false), true);
        assert.equal(needsReload(model, { ...model, shot: 'full' }, 'companion', true), false);
        assert.equal(needsReload(model, { ...model, model_id: 'b' }, 'companion', true), false);
        assert.equal(needsReload(model, { ...model, model_id: 'b' }, 'companion', false), true);
        assert.equal(needsReload(OBS_PNG, { ...OBS_PNG, avatar_backend: 'vtube_studio' }, null, false), true);
        assert.equal(needsReload(OBS_PNG, { ...OBS_PNG, avatar_backend: 'vtube_studio' }, 'companion', false), false);
    });
});
