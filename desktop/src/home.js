/** Where she lives on this computer, and what is there already. */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';

const NAME = 'projectBEA';

export function isHers(folder) {
    try {
        return readFileSync(path.join(folder, 'pyproject.toml'), 'utf8').includes('name = "projectbea"');
    } catch {
        return false;
    }
}

/**
 * `missing`: nothing there. `unfinished`: an installation that stopped halfway.
 * `old`: from before she knew how to talk to this app. `ready`: to be started.
 */
export function stateOf(folder) {
    if (!isHers(folder)) return 'missing';
    if (!existsSync(path.join(folder, '.venv'))) return 'unfinished';
    return existsSync(path.join(folder, 'src', 'desktop.py')) ? 'ready' : 'old';
}

/** The language chosen for her, '' before there is one or when she picks it by herself. */
export function languageOf(folder) {
    try {
        const { language } = JSON.parse(readFileSync(path.join(folder, 'config.json'), 'utf8'));
        return typeof language === 'string' && language !== 'auto' ? language : '';
    } catch {
        return '';
    }
}

/** The folder to put her in when somebody chose `parent`: that one, if she is in it. */
export const inside = (parent) => (isHers(parent) ? parent : path.join(parent, NAME));

export class Home {
    /** `file` is where the folder is remembered; `user` is the person's own folder. */
    constructor(file, user, env = process.env) {
        this.file = file;
        this.told = env.BEA_DIR ? path.resolve(env.BEA_DIR) : '';
        this.fallback = path.join(user, NAME);
        this.chosen = this.told || this.#remembered();
    }

    #remembered() {
        try {
            const { folder } = JSON.parse(readFileSync(this.file, 'utf8'));
            return typeof folder === 'string' ? folder : '';
        } catch {
            return '';
        }
    }

    /** Whether she has a place already, or has to be looked for. */
    get known() {
        return Boolean(this.told) || (this.chosen !== '' && isHers(this.chosen));
    }

    /** Where install.sh puts her too: whoever already has her finds her here. */
    get folder() {
        return this.chosen || this.fallback;
    }

    remember(folder) {
        this.chosen = folder;
        if (this.told) return;
        mkdirSync(path.dirname(this.file), { recursive: true });
        writeFileSync(this.file, JSON.stringify({ folder }, null, 2));
    }
}
