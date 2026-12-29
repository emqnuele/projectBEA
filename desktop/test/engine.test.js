import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import test from 'node:test';
import { Engine, environment } from '../src/engine.js';
import { lines, read } from '../src/protocol.js';

/** An engine whose uv is a few lines of node, one program for each time it is started. */
function engine(...programs) {
    const calls = [];
    const made = new Engine({
        uv: 'uv',
        bootstrap: import.meta.filename,
        start: (program, args, options) => {
            calls.push(args);
            return spawn(process.execPath, ['-e', programs[Math.min(calls.length, programs.length) - 1]], options);
        },
    });
    made.calls = calls;
    made.said = [];
    made.on('said', (what) => made.said.push(what));
    return made;
}

const ready = (made) => new Promise((resolve) => { made.on('said', (s) => s.event === 'ready' && resolve()); });
const AWAKE = "console.log('@bea {\"event\":\"ready\"}');";
const here = import.meta.dirname;

test('she starts again when she asks to, and only then', async () => {
    const made = engine('process.exit(75)', 'process.exit(75)', 'process.exit(0)');
    let restarts = 0;
    const how = await made.wake(here, () => { restarts += 1; });
    assert.equal(how.code, 0);
    assert.equal(restarts, 2);
    assert.equal(made.calls.length, 3);
});

test('she is asked to stop, not killed, and what she saves is waited for', async () => {
    const made = engine(`${AWAKE} process.stdin.on('data', (d) => {
        if (String(d) === 'stop\\n') setTimeout(() => { console.log('@bea {"event":"saved"}'); process.exit(0); }, 200);
    });`);
    const life = made.wake(here);
    await ready(made);
    await made.stop();
    assert.equal(made.running, false);
    assert.ok(made.said.some((s) => s.event === 'saved'));
    assert.equal((await life).stopped, true);
});

test('one who does not stop is stopped', async () => {
    const made = engine(`${AWAKE} process.stdin.resume(); setInterval(() => {}, 1000);`);
    const life = made.wake(here);
    await ready(made);
    await made.stop(100);
    assert.equal(made.running, false);
    assert.equal((await life).stopped, true);
});

test('a stop is not taken for a restart, whatever she leaves with', async () => {
    const made = engine(`${AWAKE} process.stdin.on('data', () => process.exit(75));`);
    const life = made.wake(here);
    await ready(made);
    await made.stop();
    assert.equal((await life).stopped, true);
    assert.equal(made.calls.length, 1);
});

test('a download is given up at once: it goes on from there the next time', async () => {
    const made = engine(`${AWAKE} setInterval(() => {}, 1000);`);
    const life = made.install(here);
    await ready(made);
    const began = Date.now();
    await made.stop();
    assert.ok(Date.now() - began < 10_000);
    assert.equal((await life).stopped, true);
});

test('what went wrong is her own words when she has some, else the end of the log', async () => {
    const hers = await engine("console.error('noise'); console.log('@bea {\"event\":\"error\",\"message\":\"no space\"}'); process.exit(1)").wake(here);
    assert.deepEqual([hers.code, hers.error], [1, 'no space']);
    const uvs = await engine("console.error('error: no internet'); process.exit(2)").wake(here);
    assert.deepEqual([uvs.code, uvs.error], [2, 'error: no internet']);
});

test('a uv that is not there is an error to show, not a crash', async () => {
    const made = new Engine({ uv: '/nowhere/uv', bootstrap: import.meta.filename });
    const how = await made.wake(here);
    assert.notEqual(how.code, 0);
    assert.match(how.error, /ENOENT/);
    assert.equal(made.running, false);
});

test('the libraries of the appimage stay out of python', () => {
    const env = environment({
        APPDIR: '/tmp/.mount_Bea', PATH: '/tmp/.mount_Bea/usr/sbin:/usr/bin', LD_LIBRARY_PATH: '/tmp/.mount_Bea/usr/lib',
        VIRTUAL_ENV: '/somewhere', HOME: '/home/robin',
    }, '/uv', 'linux');
    assert.equal(env.LD_LIBRARY_PATH, undefined);
    assert.equal(env.VIRTUAL_ENV, undefined);
    assert.ok(!env.PATH.includes('.mount_Bea') && env.PATH.startsWith('/usr/bin'));
    assert.equal(env.HOME, '/home/robin');
    assert.equal(env.UV, '/uv');
});

test('a line that arrives in two pieces is one line', () => {
    const got = [];
    const feed = lines((line) => got.push(line));
    feed('@bea {"event":');
    feed('"step"}\r\nand ');
    feed('more\n');
    assert.deepEqual(got, ['@bea {"event":"step"}', 'and more']);
    assert.deepEqual(read(got[0]), { event: 'step' });
    assert.equal(read(got[1]), null);
    assert.equal(read('@bea not json'), null);
});
