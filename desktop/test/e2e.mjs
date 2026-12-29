/**
 * The app that ships, on this machine, the way somebody uses it: installs her
 * for real, finds her page, turns her off from it, opens her again, and dies.
 *
 *     npm run e2e -- <the packaged program>
 *
 * BEA_REPO and BEA_BRANCH say which of her to install. Screenshots go to shots/.
 */
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { chromium } from 'playwright-core';

const program = path.resolve(process.argv[2]);
const place = mkdtempSync(path.join(tmpdir(), 'bea-e2e-'));
const folder = path.join(place, 'projectBEA');
const shots = path.join(import.meta.dirname, '..', 'shots');
const PORT = 9333;
const INSTALL_MS = 25 * 60_000;
mkdirSync(shots, { recursive: true });

const wait = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });
async function until(what, check, ms) {
    const end = Date.now() + ms;
    while (Date.now() < end) {
        const got = await check();
        if (got) return got;
        await wait(500);
    }
    throw new Error(`waited ${ms / 1000}s for: ${what}`);
}
const note = (text) => console.log(`${new Date().toISOString().slice(11, 19)}  ${text}`);
const answers = (url) => fetch(`${url}/health`).then((r) => r.ok, () => false);
const engineFile = path.join(folder, 'data', 'run', 'engine.json');

async function open() {
    const child = spawn(program, [
        `--remote-debugging-port=${PORT}`, `--user-data-dir=${path.join(place, 'app')}`,
        // root, in a container, is the one place chromium's sandbox cannot be
        ...(process.getuid?.() === 0 ? ['--no-sandbox'] : []),
    ], { env: { ...process.env, BEA_DIR: folder }, stdio: 'inherit' });
    const gone = new Promise((resolve) => { child.once('exit', resolve); });
    const browser = await until('the app to open', () => chromium.connectOverCDP(`http://127.0.0.1:${PORT}`).catch(() => null), 60_000);
    const page = await until('its window', () => browser.contexts()[0]?.pages()[0], 30_000);
    return { child, gone, page };
}

async function herPage(page, ms) {
    await until('her page', async () => {
        const problem = await page.locator('#problem').textContent({ timeout: 1000 }).catch(() => '');
        if (problem) throw new Error(`the app says: ${problem}`);
        return page.url().startsWith('http://127.0.0.1:');
    }, ms);
    await until('something drawn on it', () => page.locator('#root > *').count().catch(() => 0), 60_000);
    // signed in, which the page does by itself in its first moments: a closed door answers 401
    await until('her page to be signed in', () => page.evaluate(
        () => fetch('/status').then((r) => r.status === 200),
    ).catch(() => false), 30_000);
    const url = new URL(page.url()).origin;
    assert.ok(await answers(url));
    return url;
}

let app;
try {
    note('first time');
    app = await open();
    await app.page.locator('#install').waitFor({ timeout: 30_000 });
    await app.page.screenshot({ path: path.join(shots, '1-welcome.png') });
    // a page of the app, and only that, may talk to it
    assert.equal(await app.page.evaluate(() => typeof window.app), 'object');
    await app.page.locator('#install').click();
    await app.page.locator('#steps li.now').waitFor({ timeout: 60_000 });
    await wait(3000);
    await app.page.screenshot({ path: path.join(shots, '2-installing.png') });
    let url = await herPage(app.page, INSTALL_MS);
    note(`she is on, at ${url}`);
    assert.equal(await app.page.evaluate(() => typeof window.app), 'undefined');
    await wait(3000);
    await app.page.screenshot({ path: path.join(shots, '3-her-page.png') });

    note('restarted from her page');
    const first = JSON.parse(readFileSync(engineFile, 'utf8')).pid;
    assert.equal(await app.page.evaluate(() => fetch('/system/restart', { method: 'POST', headers: { 'X-Bea-Request': '1' } }).then((r) => r.status)), 202);
    await until('another engine', () => {
        try { return JSON.parse(readFileSync(engineFile, 'utf8')).pid !== first; } catch { return false; }
    }, 180_000);
    await until('it to answer', () => answers(url), 60_000);

    note('turned off from her page');
    assert.equal(await app.page.evaluate(() => fetch('/system/stop', { method: 'POST', headers: { 'X-Bea-Request': '1' } }).then((r) => r.status)), 202);
    await Promise.race([app.gone, wait(60_000).then(() => { throw new Error('the app stayed open'); })]);
    assert.equal(await answers(url), false);
    assert.ok(!existsSync(engineFile));

    note('second time');
    app = await open();
    url = await herPage(app.page, 180_000);

    note('the app dies, and she does not stay behind');
    app.child.kill('SIGKILL');
    await until('her to stop on her own', async () => !(await answers(url)), 60_000);
    await until('her to have put things away', () => !existsSync(engineFile), 60_000);
    note('all of it works');
    process.exit(0);
} catch (e) {
    console.error(e);
    await app?.page.screenshot({ path: path.join(shots, 'failed.png') }).catch(() => {});
    for (const file of [path.join(place, 'app', 'app.log'), path.join(folder, 'data', 'run', 'bea.log')]) {
        if (existsSync(file)) console.error(`--- ${file}\n${readFileSync(file, 'utf8').slice(-5000)}`);
    }
    app?.child.kill('SIGKILL');
    process.exit(1);
}
