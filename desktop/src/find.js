/**
 * Bea, on a computer where the app has never been opened.
 *
 * She may be anywhere: the terminal installer puts her in whatever folder the
 * terminal was in. Offering to install her to somebody who has her would give
 * them a second one that remembers nothing, so she is looked for first, in the
 * places she says she is and a few likely ones. The disk is not searched.
 */
import { readdirSync, readFileSync, realpathSync, statSync } from 'node:fs';
import path from 'node:path';
import { originOf } from './address.js';
import { inside, isHers, stateOf } from './home.js';

const WRITTEN_BY = 'bea --install-launcher';

/**
 * Her folder, out of the `bea` command that src/setup/launcher.py writes. The
 * command is read and never run. '' when it is not hers, or says something else.
 */
export function folderIn(command, windows = process.platform === 'win32') {
    if (!command.includes(WRITTEN_BY)) return '';
    let script = '';
    if (windows) {
        script = (/^@call "([^"]+)"/m.exec(command)?.[1] || '').replaceAll('%%', '%');
    } else {
        // as python's shlex.quote leaves it: bare, or in single quotes with '"'"' for one of its own
        const said = /^exec (.+) "\$@"$/m.exec(command)?.[1] || '';
        script = said.startsWith("'") ? said.slice(1, -1).replaceAll(`'"'"'`, "'") : said;
    }
    const at = windows ? path.win32 : path.posix;
    // <her folder>/data/launcher/bea
    if (!at.isAbsolute(script) || at.basename(at.dirname(script)) !== 'launcher') return '';
    return at.dirname(at.dirname(at.dirname(script)));
}

function commanded(user) {
    const name = process.platform === 'win32' ? 'bea.cmd' : 'bea';
    try {
        return folderIn(readFileSync(path.join(user, '.local', 'bin', name), 'utf8'));
    } catch {
        return '';
    }
}

/** When she last wrote in her memory, in milliseconds. 0 for one who has none. */
export function lastUsed(folder) {
    return Math.max(...['bea.db', 'bea.db-wal'].map((name) => {
        try {
            return statSync(path.join(folder, 'data', name)).mtimeMs;
        } catch {
            return 0;
        }
    }));
}

// a mac asks for permission before anybody looks in these
const PRIVATE = ['Desktop', 'Documents', 'Downloads', 'Library', 'Movies', 'Music', 'Pictures', 'Public'];

/** The folders in the person's own one: `projects`, `code`, whatever they call theirs. */
function around(user) {
    try {
        return readdirSync(user, { withFileTypes: true })
            .filter((one) => one.isDirectory() && !one.name.startsWith('.') && !PRIVATE.includes(one.name))
            .map((one) => path.join(user, one.name));
    } catch {
        return [];
    }
}

/** Every Bea there is, the last one used first. `places` are folders she may have been put in. */
export function findHer(user, places = []) {
    const found = new Map();
    for (const folder of [commanded(user), ...[user, ...around(user), ...places].map(inside)]) {
        if (!folder || !isHers(folder)) continue;
        // two ways to the same folder are one Bea
        found.set(realpathSync.native(folder), folder);
    }
    return [...found.values()]
        .map((folder) => ({ folder, state: stateOf(folder), used: lastUsed(folder) }))
        .sort((a, b) => b.used - a.used);
}

/** Whether the one in `folder` is on right now, whoever started her. */
export async function isOn(folder) {
    try {
        const { url } = JSON.parse(readFileSync(path.join(folder, 'data', 'run', 'engine.json'), 'utf8'));
        const origin = originOf(url);
        if (!origin) return false;
        // any answer is one: a file left by a crash gets none
        await fetch(`${origin}/health`, { signal: AbortSignal.timeout(3000) });
        return true;
    } catch {
        return false;
    }
}
