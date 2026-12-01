import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { createPushToTalk } from '../src/companion/pushToTalk.js';

function rig({ size = 5000 } = {}) {
    const log = { opened: 0, discarded: 0, takes: [], errors: [] };
    let grant;
    let deny;
    const mic = createPushToTalk({
        open: () => new Promise((resolve, reject) => {
            log.opened += 1;
            grant = () => resolve({
                stop: async () => ({ blob: { size }, extension: 'webm' }),
                discard: () => { log.discarded += 1; },
            });
            deny = reject;
        }),
        onTake: (take) => log.takes.push(take),
        onError: (error) => log.errors.push(error.message),
    });
    return { mic, log, grant: () => grant(), deny: (e) => deny(e) };
}

describe('push to talk', () => {
    it('sends what was said between press and release', async () => {
        const { mic, log, grant } = rig();
        const pressed = mic.press();
        grant();
        await pressed;
        assert.equal(mic.status, 'recording');

        await mic.release();

        assert.equal(log.takes.length, 1);
        assert.equal(mic.status, 'idle');
    });

    it('releasing before the mic opens records nothing', async () => {
        const { mic, log, grant } = rig();
        const pressed = mic.press();
        await mic.release();
        grant();
        await pressed;

        assert.equal(log.discarded, 1);
        assert.equal(log.takes.length, 0);
        assert.equal(mic.status, 'idle');
    });

    it('a second press while the mic is opening asks for it once', async () => {
        const { mic, log, grant } = rig();
        const pressed = mic.press();
        await mic.release();
        mic.press();
        grant();
        await pressed;

        assert.equal(log.opened, 1);
        assert.equal(mic.status, 'recording');
    });

    it('a tap is not sent', async () => {
        const { mic, log, grant } = rig({ size: 100 });
        const pressed = mic.press();
        grant();
        await pressed;
        await mic.release();

        assert.equal(log.takes.length, 0);
    });

    it('a refused microphone is reported and can be tried again', async () => {
        const { mic, log, deny } = rig();
        const pressed = mic.press();
        deny(new Error('denied'));
        await pressed;

        assert.deepEqual(log.errors, ['denied']);
        mic.press();
        assert.equal(log.opened, 2);
    });

    it('cancelling throws the take away', async () => {
        const { mic, log, grant } = rig();
        const pressed = mic.press();
        grant();
        await pressed;

        mic.cancel();
        await mic.release();

        assert.equal(log.discarded, 1);
        assert.equal(log.takes.length, 0);
    });
});
