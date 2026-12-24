/**
 * What the dashboard offers when there is a new version. In docker it can only
 * point at a command on the host, and must never look like a button that works.
 */

import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { dockerUpdate, updateId, updateLabel } from '../src/lib/update.js';

const DOCKER = { supported: true, command: 'make docker-update', latest: '', latest_version: '2.27.0', available: true };
const GIT = { supported: true, command: '', latest: '96f7125b', latest_version: '', behind: 3, available: true };

describe('an update in docker', () => {
    it('names the new version and the command to copy', () => {
        const shown = dockerUpdate(DOCKER);

        assert.match(shown.title, /2\.27\.0/);
        assert.equal(shown.command, 'make docker-update');
    });

    it('a check that failed does not claim she is up to date', () => {
        const shown = dockerUpdate({ ...DOCKER, latest_version: '', available: false, reason: 'no network' });

        assert.doesNotMatch(shown.title, /up to date/);
        assert.equal(shown.detail, 'no network');
    });

    it('the pill shows a version, and "not now" hides that version only', () => {
        assert.equal(updateLabel(DOCKER), 'Update · 2.27.0');
        assert.notEqual(updateId(DOCKER), updateId({ ...DOCKER, latest_version: '2.28.0' }));
    });
});

describe('an update of a checkout', () => {
    it('is left to the screens that can install it', () => {
        assert.equal(dockerUpdate(GIT), null);
        assert.equal(updateLabel(GIT), 'Update · 3');
        assert.equal(updateId(GIT), '96f7125b');
    });
});
