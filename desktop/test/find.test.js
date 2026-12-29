import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, realpathSync, rmSync, symlinkSync, utimesSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { findHer, folderIn, isOn } from '../src/find.js';
import { Home } from '../src/home.js';

const WINDOWS = process.platform === 'win32';

function user(t) {
    const folder = realpathSync.native(mkdtempSync(path.join(tmpdir(), 'bea-find-')));
    t.after(() => rmSync(folder, { recursive: true, force: true }));
    return folder;
}

function put(folder, usedAt = 0) {
    mkdirSync(path.join(folder, 'data', 'run'), { recursive: true });
    mkdirSync(path.join(folder, '.venv'));
    writeFileSync(path.join(folder, 'pyproject.toml'), '[project]\nname = "projectbea"\n');
    if (usedAt) {
        writeFileSync(path.join(folder, 'data', 'bea.db'), '');
        utimesSync(path.join(folder, 'data', 'bea.db'), usedAt, usedAt);
    }
    return folder;
}

/** The `bea` command the way src/setup/launcher.py writes it on this system. */
function command(home, folder) {
    const bin = path.join(home, '.local', 'bin');
    mkdirSync(bin, { recursive: true });
    const script = path.join(folder, 'data', 'launcher', WINDOWS ? 'bea.cmd' : 'bea');
    writeFileSync(path.join(bin, WINDOWS ? 'bea.cmd' : 'bea'), WINDOWS
        ? `@rem written by \`bea --install-launcher\`\r\n@call "${script}" %*\r\n`
        : `#!/bin/sh\n# written by \`bea --install-launcher\`\nexec '${script}' "$@"\n`);
}

const folders = (found) => found.map((one) => one.folder);

test('one installed in an odd place is found by the command she left', (t) => {
    const home = user(t);
    const hers = put(path.join(home, 'my stuff', 'projectBEA'));
    command(home, hers);
    assert.deepEqual(findHer(home), [{ folder: hers, state: 'old', used: 0 }]);
});

test('one in the folder somebody keeps their projects in is found with nothing to say so', (t) => {
    const home = user(t);
    const hers = put(path.join(home, 'projects', 'projectBEA'));
    const renamed = put(path.join(home, 'my-bea'), 1_000);
    assert.deepEqual(folders(findHer(home)), [renamed, hers]);
});

test('one from before that command is found where people put things', (t) => {
    const home = user(t);
    const hers = put(path.join(home, 'Desktop', 'projectBEA'));
    assert.deepEqual(findHer(home), []);
    assert.deepEqual(folders(findHer(home, [path.join(home, 'Desktop'), path.join(home, 'nowhere')])), [hers]);
});

test('of several the last one used comes first', (t) => {
    const home = user(t);
    const first = put(path.join(home, 'projectBEA'), 1_000);
    const never = put(path.join(home, 'Documents', 'projectBEA'));
    const last = put(path.join(home, 'Desktop', 'projectBEA'), 2_000);
    assert.deepEqual(folders(findHer(home, [path.join(home, 'Documents'), path.join(home, 'Desktop')])), [last, first, never]);
});

test('the same one found twice is one', (t) => {
    const home = user(t);
    const hers = put(path.join(home, 'projectBEA'));
    command(home, hers);
    symlinkSync(home, path.join(home, 'link'), 'junction');
    assert.equal(findHer(home, [path.join(home, 'link')]).length, 1);
});

test('a command whose folder is gone finds nobody', (t) => {
    const home = user(t);
    command(home, path.join(home, 'gone'));
    assert.deepEqual(findHer(home), []);
});

test('the command is read as each system quotes it', () => {
    const posix = (quoted) => folderIn(`#!/bin/sh\n# written by \`bea --install-launcher\`\nexec ${quoted} "$@"\n`, false);
    assert.equal(posix('/home/robin/projectBEA/data/launcher/bea'), '/home/robin/projectBEA');
    assert.equal(posix(`'/home/robin/Bea'"'"'s place/data/launcher/bea'`), "/home/robin/Bea's place");
    assert.equal(folderIn('@rem written by `bea --install-launcher`\r\n@call "C:\\100%% hers\\data\\launcher\\bea.cmd" %*\r\n', true), 'C:\\100% hers');
});

test("somebody else's program called bea says nothing about her", () => {
    assert.equal(folderIn('#!/bin/sh\nexec /opt/bea/data/launcher/bea "$@"\n', false), '');
    assert.equal(folderIn('# written by `bea --install-launcher`\nexec /usr/bin/bea "$@"\n', false), '');
});

test('she is looked for until she has a place, and again when that place is gone', (t) => {
    const folder = user(t);
    const file = path.join(folder, 'app', 'home.json');
    const home = new Home(file, folder, {});
    assert.equal(home.known, false);
    const hers = put(path.join(folder, 'elsewhere'));
    home.remember(hers);
    assert.equal(new Home(file, folder, {}).known, true);
    rmSync(hers, { recursive: true });
    assert.equal(new Home(file, folder, {}).known, false);
});

test('one that is on is known by her answer, not by the file a crash leaves', async (t) => {
    const hers = put(path.join(user(t), 'projectBEA'));
    assert.equal(await isOn(hers), false);
    const server = createServer((_request, answer) => answer.end('{}'));
    await new Promise((resolve) => { server.listen(0, '127.0.0.1', resolve); });
    writeFileSync(path.join(hers, 'data', 'run', 'engine.json'), JSON.stringify({ url: `http://127.0.0.1:${server.address().port}` }));
    assert.equal(await isOn(hers), true);
    server.closeAllConnections();
    await new Promise((resolve) => { server.close(resolve); });
    assert.equal(await isOn(hers), false);
});
