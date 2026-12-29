// The browser's half of dashboard_bench.py, which starts it: opens her pages the way
// somebody clicks through them and prints what each one took, as json.
//
//     node dashboard_bench.mjs <address> <cookie> <rounds> <idle seconds>

import { createRequire } from 'node:module';
import { execSync } from 'node:child_process';
import { join } from 'node:path';

const require = createRequire(import.meta.url);
function playwright() {
    try { return require('playwright'); } catch { /* not next to this file: the global one */ }
    return require(join(execSync('npm root -g').toString().trim(), 'playwright'));
}

const [address, cookie, rounds, idle, only] = process.argv.slice(2);
const ROUNDS = Number(rounds);

// `rtt` is added to every request, which is what a page that asks in turns pays for
const LINKS = {
    'this machine': null,
    'remote, 60 ms': { latency: 60, down: 20e6 / 8, up: 5e6 / 8 },
    'phone, 150 ms': { latency: 150, down: 4e6 / 8, up: 1e6 / 8 },
};

// a page, and the text only it draws once it knows what it is about
const PAGES = [
    ['companion', '/dashboard/companion', { text: 'Last word' }],
    ['plan', '/dashboard/plan', { text: 'Objective 3' }],
    ['skills', '/dashboard/skills', { css: 'main [role="switch"]' }],
    ['memory', '/dashboard/memory', { text: 'Person 3' }],
    ['usage', '/dashboard/usage', { text: 'scripted' }],
    ['dreams', '/dashboard/dreams', { css: 'main a[href^="/dashboard/dreams/"]' }],
    ['settings', '/dashboard/settings', { css: 'main a[href*="/settings/voice"]' }],
    ['overview', '/dashboard', { text: 'Objective 0' }],
];

const middle = (list) => [...list].sort((a, b) => a - b)[Math.floor(list.length / 2)];
const ms = (n) => Math.round(n);
const kb = (n) => Math.round(n / 1024);

/** Runs in the page: clicks, and says how long until `sign` is painted. */
function visit({ to, sign }) {
    return new Promise((resolve, reject) => {
        const link = [...document.querySelectorAll('nav a')].find((a) => a.getAttribute('href') === to);
        if (!link) { reject(new Error(`no link to ${to}`)); return; }
        const started = performance.now();
        const there = () => {
            if (location.pathname !== to) return false;
            const main = document.querySelector('main');
            if (!main || main.querySelector('[aria-busy="true"]')) return false;
            return sign.css ? Boolean(document.querySelector(sign.css)) : main.textContent.includes(sign.text);
        };
        const look = () => {
            if (there()) requestAnimationFrame(() => resolve(performance.now() - started));
            else if (performance.now() - started > 30_000) reject(new Error(`${to} never came`));
            else requestAnimationFrame(look);
        };
        link.click();
        requestAnimationFrame(look);
    });
}

const { chromium } = playwright();
const browser = await chromium.launch();
const out = { opening: {}, 'first visit': {}, 'going back': {}, 'every page once more': {}, 'looking at it': {} };
// long enough to look at a page before leaving it
const LOOK_MS = 400;

async function open(link) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'en-US' });
    const [name, ...value] = cookie.split('=');
    await context.addCookies([{ name, value: value.join('='), url: address }]);
    // the menu unfolded, so every page is one click away
    await context.addInitScript(() => localStorage.setItem('bea.sidebar.behind', 'open'));
    const page = await context.newPage();
    const cdp = await context.newCDPSession(page);
    await cdp.send('Network.enable');
    await cdp.send('Performance.enable');
    if (link) {
        await cdp.send('Network.emulateNetworkConditions', {
            offline: false, latency: link.latency, downloadThroughput: link.down, uploadThroughput: link.up,
        });
    }
    const net = { requests: 0, bytes: 0 };
    const cached = new Set();
    cdp.on('Network.requestServedFromCache', (e) => cached.add(e.requestId));
    cdp.on('Network.responseReceived', (e) => {
        if (!cached.has(e.requestId) && !e.response.fromDiskCache) net.requests += 1;
    });
    cdp.on('Network.loadingFinished', (e) => { net.bytes += e.encodedDataLength; });
    return { context, page, cdp, net };
}

/** From the address to the overview with her data on it. */
async function arrive(page) {
    const started = performance.now();
    await page.goto(`${address}/dashboard`, { waitUntil: 'commit' });
    await page.waitForFunction(() => document.querySelector('main')?.textContent.includes('Objective 0'),
        null, { polling: 'raf', timeout: 60_000 });
    return performance.now() - started;
}

async function cost(cdp) {
    const { metrics } = await cdp.send('Performance.getMetrics');
    const of = (name) => metrics.find((m) => m.name === name).value * 1000;
    return { task: of('TaskDuration'), script: of('ScriptDuration') };
}

async function measure([label, link]) {
    const cold = []; const warm = []; let coldNet; let warmNet; let tourNet;
    const first = {}; const again = {};
    for (let round = 0; round < ROUNDS; round += 1) {
        const { context, page, net } = await open(link);
        cold.push(await arrive(page));
        await page.waitForTimeout(link ? 3000 : 1500);
        coldNet = { ...net };
        for (const into of [first, again]) {
            net.requests = 0; net.bytes = 0;
            for (const [name, to, sign] of PAGES) {
                (into[name] ||= []).push(await page.evaluate(visit, { to, sign }));
                await page.waitForTimeout(LOOK_MS);
            }
        }
        tourNet = { ...net };
        net.requests = 0; net.bytes = 0;
        warm.push(await arrive(page));
        await page.waitForTimeout(link ? 1500 : 500);
        warmNet = { ...net };
        await context.close();
    }
    out.opening[label] = {
        'cold ms': ms(middle(cold)), 'cold kB': kb(coldNet.bytes), 'cold requests': coldNet.requests,
        'again ms': ms(middle(warm)), 'again kB': kb(warmNet.bytes), 'again requests': warmNet.requests,
    };
    const row = (visits) => Object.fromEntries(PAGES.map(([name]) => [name, ms(middle(visits[name]))]));
    out['first visit'][label] = row(first);
    out['going back'][label] = row(again);
    out['every page once more'][label] = { kB: kb(tourNet.bytes), requests: tourNet.requests };
}

// one after the other: side by side they would take the processor from each other
for (const link of Object.entries(LINKS)) {
    if (!only || link[0].startsWith(only)) await measure(link);
}

// nobody touches it: what a dashboard left open keeps asking for and drawing
{
    const { context, page, cdp, net } = await open(null);
    await arrive(page);
    // a mouse now and then: after thirty seconds without one everything rests
    await page.mouse.move(400, 400);
    // what is fetched ahead is fetched once, and is not what leaving it open costs
    await page.waitForTimeout(12_000);
    net.requests = 0; net.bytes = 0;
    const before = await cost(cdp);
    await page.waitForTimeout(Number(idle) * 1000);
    const after = await cost(cdp);
    out['looking at it'].overview = {
        'requests/min': Math.round((net.requests * 60) / idle),
        'kB/min': Math.round((net.bytes / 1024) * (60 / idle)),
        'script ms/min': Math.round((after.script - before.script) * (60 / idle)),
        'main thread ms/min': Math.round((after.task - before.task) * (60 / idle)),
    };
    await context.close();
}

await browser.close();
console.log(JSON.stringify(out));
