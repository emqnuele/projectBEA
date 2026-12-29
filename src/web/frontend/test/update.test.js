/**
 * What the dashboard offers when there is a new version. In docker it can only
 * point at a command on the host, and must never look like a button that works.
 */

import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { checkState, dockerUpdate, offered, putOff, updateId, updateLabel } from '../src/lib/update.js';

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

describe('what a check came to', () => {
    it('never calls an install unable to update before there is an answer', () => {
        assert.equal(checkState(null, true), 'checking');
        assert.equal(checkState(null, false), 'failed');
    });

    it('a check that failed is neither up to date nor unsupported', () => {
        assert.equal(checkState({ supported: true, available: false, reason: 'offline' }, false), 'failed');
    });

    it('tells the real answers apart', () => {
        assert.equal(checkState({ supported: false, reason: 'a zip' }, false), 'unsupported');
        assert.equal(checkState(GIT, false), 'available');
        assert.equal(checkState({ ...GIT, available: false, reason: '' }, false), 'current');
    });
});

describe('a new version', () => {
    const status = { available: true, latest: 'abc' };

    it('is offered until it is put off', () => {
        const before = new Set();
        const after = putOff(before, 'abc');
        assert.equal(offered(status, before), true);
        assert.equal(offered(status, after), false);
    });

    it('can be put off in docker, where only the version is known', () => {
        const dismissed = putOff(new Set(), updateId(DOCKER));
        assert.equal(offered(DOCKER, dismissed), false);
        assert.equal(offered({ ...DOCKER, latest_version: '2.28.0' }, dismissed), true);
    });

    it('is offered again when a newer one comes out', () => {
        const dismissed = putOff(new Set(), 'abc');
        assert.equal(offered({ available: true, latest: 'def' }, dismissed), true);
        assert.equal(offered(status, putOff(dismissed, 'def')), false);
    });

    it('is put off in a new set, so the screen is drawn again', () => {
        const before = new Set(['abc']);
        const after = putOff(before, 'def');
        assert.notEqual(after, before);
        assert.deepEqual([...before], ['abc']);
    });

    it('is not offered when there is none, or nothing was read yet', () => {
        assert.equal(offered({ available: false, latest: 'abc' }, new Set()), false);
        assert.equal(offered(null, new Set()), false);
    });
});
