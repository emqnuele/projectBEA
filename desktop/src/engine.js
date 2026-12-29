/** Her process: installing it, updating it, starting it and stopping it. Knows nothing of windows. */
import { spawn } from 'node:child_process';
import { EventEmitter } from 'node:events';
import path from 'node:path';
import { lines, read } from './protocol.js';

// what she exits with when she is to be started again (src/setup/launcher.py)
export const RESTART = 75;
// she saves what she was told with a model, and then stops the skills: 30 and 10 seconds of her own
export const STOP_PATIENCE = 45_000;
const TAIL = 40;

const NOT_HERS = ['VIRTUAL_ENV', 'PYTHONPATH', 'PYTHONHOME', 'NODE_OPTIONS', 'ELECTRON_RUN_AS_NODE',
    'APPDIR', 'APPIMAGE', 'ARGV0', 'OWD', 'CHROME_DESKTOP'];

/** The environment for what this app starts: the person's, without what is only about the app. */
export function environment(base, uv, platform = process.platform) {
    const env = { ...base };
    for (const name of NOT_HERS) delete env[name];
    if (base.APPDIR) {
        // an appimage puts its own libraries in front, and python would load those
        for (const [name, value] of Object.entries(env)) {
            if (!value?.includes(base.APPDIR)) continue;
            const kept = value.split(':').filter((part) => part && !part.startsWith(base.APPDIR)).join(':');
            if (kept) env[name] = kept;
            else delete env[name];
        }
    }
    if (platform !== 'win32') {
        // started from an icon there is no shell profile, and homebrew's programs are not on PATH
        const usual = ['/opt/homebrew/bin', '/usr/local/bin'];
        const now = (env.PATH || '/usr/bin:/bin:/usr/sbin:/sbin').split(':');
        env.PATH = [...now, ...usual.filter((folder) => !now.includes(folder))].join(':');
    }
    return { ...env, UV: uv, BEA_APP: '1', BEA_LAUNCHER: '1', PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1' };
}

/**
 * Events: `said` (a line of the protocol), `log` (any other line of stderr).
 */
export class Engine extends EventEmitter {
    #child = null;
    #stopping = false;
    #listens = false;
    #over = null;

    constructor({ uv, bootstrap, env = process.env, start = spawn }) {
        super();
        this.uv = uv;
        this.bootstrap = bootstrap;
        this.env = environment(env, uv);
        this.start = start;
    }

    get running() {
        return this.#child !== null;
    }

    /** Runs uv to its end. Resolves with its exit code, and what it last complained about. */
    #run(args, cwd, env = {}) {
        if (this.#child) throw new Error('something of hers is already running');
        this.#stopping = false;
        this.#listens = false;
        this.#over = new Promise((resolve) => {
            const tail = [];
            const keep = (line) => {
                tail.push(line);
                if (tail.length > TAIL) tail.shift();
            };
            let error = '';
            let over = false;
            const child = this.start(this.uv, args, {
                cwd,
                env: { ...this.env, ...env },
                stdio: ['pipe', 'pipe', 'pipe'],
                windowsHide: true,
                // a group of its own, so that all of it can be stopped at once
                detached: process.platform !== 'win32',
            });
            this.#child = child;
            const end = (code) => {
                if (over) return;
                over = true;
                this.#child = null;
                resolve({ code, error: error || tail.join('\n'), stopped: this.#stopping });
            };
            child.stdin.on('error', () => {});
            child.stdout.setEncoding('utf8').on('data', lines((line) => {
                const said = read(line);
                if (!said) {
                    // the updater explains itself here. Her own start does not: it prints a way in
                    if (!this.#listens && line.trim()) keep(line);
                    return;
                }
                if (said.event === 'error') error = said.message;
                this.emit('said', said);
            }));
            child.stderr.setEncoding('utf8').on('data', lines((line) => {
                if (!line.trim()) return;
                keep(line);
                this.emit('log', line);
            }));
            child.on('error', (e) => { error = e.message; end(-1); });
            child.on('close', (code) => end(code ?? -1));
            // something she left behind may hold her pipes open long after her
            child.on('exit', (code) => setTimeout(end, 1000, code ?? -1).unref());
        });
        return this.#over;
    }

    /** Downloads her into `folder`, or goes on from where that stopped. */
    install(folder) {
        return this.#run(['run', '--quiet', '--no-project', '--python', '>=3.11,<3.14',
            '--with', 'dulwich>=0.24', 'python', this.bootstrap], path.dirname(this.bootstrap), { BEA_DIR: folder });
    }

    /** Her own update, the one that keeps what was changed of her. */
    update(folder) {
        return this.#run(['run', '--quiet', 'bea', '--update'], folder);
    }

    /** She runs until she is stopped, and starts again when she asks to. */
    async wake(folder, onRestart = () => {}) {
        for (;;) {
            const running = this.#run(['run', '--quiet', 'bea', '--web'], folder);
            this.#listens = true;
            const how = await running;
            if (how.code !== RESTART || how.stopped) return how;
            onRestart();
        }
    }

    /** Asks her to stop, and stops waiting after a while. */
    async stop(patience = STOP_PATIENCE) {
        const child = this.#child;
        if (!child) return;
        this.#stopping = true;
        // a download has nothing to save, and goes on from here the next time
        if (this.#listens) child.stdin.end('stop\n');
        else this.kill();
        const timer = setTimeout(() => this.kill(), patience);
        await this.#over;
        clearTimeout(timer);
    }

    /** No more asking: her and everything she started. */
    kill() {
        const child = this.#child;
        if (!child?.pid) return;
        this.#stopping = true;
        if (process.platform === 'win32') {
            spawn('taskkill', ['/pid', String(child.pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' });
            return;
        }
        try {
            process.kill(-child.pid, 'SIGKILL');
        } catch { /* gone in the meantime */ }
    }
}
