/**
 * Bea, as an app.
 *
 * It is a window, a tray icon and a copy of uv: she herself is the same folder
 * the terminal installer makes, which is what lets her update without losing
 * what somebody changed of her. Closing the window leaves her on; quitting
 * turns her off, and waits for her to save what she was told.
 */
import { createWriteStream, existsSync, mkdirSync } from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import {
    app, BrowserWindow, dialog, ipcMain, Menu, nativeImage, Notification, session, shell, systemPreferences, Tray,
} from 'electron';
import { goesOutside, isHerPage, originOf } from './address.js';
import { Engine } from './engine.js';
import { findHer, isOn } from './find.js';
import { chosenFor, Home, inside, isHers, stateOf } from './home.js';
import { downloading } from './progress.js';
import { languageOf, textsFor } from './texts.js';

const HERE = import.meta.dirname;
const PAGE = path.join(HERE, 'ui', 'index.html');
const PAGE_URL = pathToFileURL(PAGE).href;
const REPO = 'https://github.com/emqnuele/projectBEA';
const HELP = 'https://projectbea.emqnuele.dev/docs/start';
const INSTALL = ['download', 'packages'];
const WAKE = ['config', 'ears', 'mind', 'voice', 'body', 'server'];

// she speaks first, and a page is not allowed a sound before a click
app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');

let window = null;
let tray = null;
let language = 'en';
let t = textsFor(language);
let home = null;
let engine = null;
let screen = { title: '' };
let her = { url: '', link: '', attached: false };
let quitting = false;
let toldStillOn = false;
// she is being installed, which people leave alone and come back to
let waitedFor = false;
// the ones on this computer, while somebody is choosing
let found = [];

if (!app.requestSingleInstanceLock()) {
    app.quit();
} else {
    app.on('second-instance', show);
    app.whenReady().then(start);
}

function uvProgram() {
    const name = process.platform === 'win32' ? 'uv.exe' : 'uv';
    if (app.isPackaged) return path.join(process.resourcesPath, 'uv', name);
    const os = { win32: 'win', darwin: 'mac' }[process.platform] || 'linux';
    return path.join(HERE, '..', 'vendor', 'uv', `${os}-${process.arch}`, name);
}

function start() {
    home = new Home(path.join(app.getPath('userData'), 'home.json'), app.getPath('home'));
    // english for who has just met her, and then the language they gave her, as her page does
    language = languageOf(home.known && chosenFor(home.folder));
    t = textsFor(language);
    engine = new Engine({
        uv: uvProgram(),
        bootstrap: app.isPackaged
            ? path.join(process.resourcesPath, 'bootstrap.py')
            : path.join(HERE, '..', '..', 'tools', 'bootstrap.py'),
    });
    engine.on('said', heard);
    engine.on('log', keepLog());
    guard();
    menu();
    makeTray();
    openWindow();
    begin();
}

/** What uv and python complain about, for the day she does not start. */
function keepLog() {
    mkdirSync(app.getPath('userData'), { recursive: true });
    const file = createWriteStream(logFile(), { flags: 'w' });
    file.on('error', () => {});
    return (line) => file.write(`${line}\n`);
}

const logFile = () => path.join(app.getPath('userData'), 'app.log');

// --- the window ---------------------------------------------------------------

function openWindow() {
    window = new BrowserWindow({
        width: 1280,
        height: 860,
        minWidth: 420,
        minHeight: 560,
        title: 'Bea',
        backgroundColor: '#08080a',
        icon: path.join(HERE, 'ui', 'bea.png'),
        autoHideMenuBar: true,
        webPreferences: {
            preload: path.join(HERE, 'preload.cjs'),
            // she goes on speaking, and moving her mouth, behind another window
            backgroundThrottling: false,
        },
    });
    window.on('close', (event) => {
        if (quitting || !engine.running) return;
        event.preventDefault();
        window.hide();
        if (her.url) sayStillOn();
    });
    window.on('closed', () => {
        window = null;
        // nothing of hers is running, so there is nothing left to be the app of
        if (!quitting) app.quit();
    });
    window.loadFile(PAGE);
}

function show() {
    if (!window) return;
    if (window.isMinimized()) window.restore();
    window.show();
    window.focus();
}

function sayStillOn() {
    if (toldStillOn || !Notification.isSupported()) return;
    toldStillOn = true;
    const note = new Notification({ title: t.stillOn, body: t.stillOnMore });
    note.on('click', show);
    note.show();
}

function sayReady() {
    waitedFor = false;
    if (window?.isFocused() || !Notification.isSupported()) return;
    const note = new Notification({ title: t.isReady, body: t.isReadyMore });
    note.on('click', show);
    note.show();
}

/** Draws one of the app's own screens, coming back from her page if that is what is shown. */
function draw(next) {
    screen = { language, ...next };
    if (!window) return;
    window.setProgressBar(-1);
    const now = window.webContents.getURL();
    if (now && now !== PAGE_URL) window.loadFile(PAGE);
    else window.webContents.send('state', screen);
}

/** The same screen with something different on it, if it is still the one being shown. */
function redraw(change) {
    screen = { ...screen, ...change };
    // on the dock and the taskbar too, for who left the window
    window?.setProgressBar(screen.progress ?? -1);
    if (window?.webContents.getURL() === PAGE_URL) window.webContents.send('state', screen);
}

async function showHer() {
    const link = her.link || her.url;
    her.link = '';  // it opens once
    try {
        await window?.loadURL(link);
    } catch (e) {
        // her page may already be on its way somewhere else, which is not a failure
        if (e.code !== 'ERR_ABORTED') problem(t.unavailable, e.message);
    }
}

// --- what is going on -----------------------------------------------------------

const stepsOf = (names, now) => names.map((name) => ({ name, label: t[name], now: name === now }));

function heard(said) {
    if (said.event === 'step') {
        // told again by one who is restarting herself: her page is waiting for that on its own
        if (screen.steps) redraw({ steps: screen.steps.map((step) => ({ ...step, now: step.name === said.step })), detail: '', progress: null });
    } else if (said.event === 'packages') {
        redraw(downloading(said, t));
    } else if (said.event === 'folder') {
        home.remember(said.path);
    } else if (said.event === 'ready') {
        const origin = originOf(said.url);
        if (!origin || !isHerPage(said.link, origin)) return;
        const before = her.url;
        her = { url: origin, link: said.link, attached: Boolean(said.attached) };
        const already = window && isHerPage(window.webContents.getURL(), origin) && before === origin;
        if (!already) showHer();
        if (waitedFor) sayReady();
    }
}

function begin() {
    if (!home.known) return meet(findHer(app.getPath('home'), process.platform === 'darwin' ? [] : likely()));
    const state = stateOf(home.folder);
    if (state === 'ready') return wake();
    if (state === 'unfinished') return install();
    if (state === 'old') return draw({ title: t.welcome, text: t.found, folder: home.folder, whereLabel: t.lives, actions: [['update', t.update]] });
    return welcome();
}

/** Looking in these makes a mac ask for permission, so there it waits for somebody to say she is here. */
const likely = () => ['desktop', 'documents', 'downloads'].flatMap((name) => {
    try {
        return [app.getPath(name)];
    } catch {
        return [];  // a linux without that folder
    }
});

function welcome() {
    draw({
        title: t.welcome, text: t.intro, actions: [['install', t.install], ['have', t.have]],
        folder: home.folder, whereLabel: t.where, changeLabel: t.change,
    });
}

/** The first time here. Which one to open is for whoever has several to say. */
function meet(ones) {
    found = ones;
    if (!found.length) return welcome();
    if (found.length === 1) {
        const [{ folder, state }] = found;
        return draw({
            title: t.already, text: state === 'old' ? t.found : t.foundReady, folder, whereLabel: t.lives,
            actions: [['pick:0', state === 'old' ? t.update : t.open], ['elsewhere', t.elsewhere]],
        });
    }
    const day = new Intl.DateTimeFormat(screen.language, { dateStyle: 'long' });
    return draw({
        title: t.several, text: t.severalMore,
        choices: found.map(({ folder, used }, i) => [`pick:${i}`, folder, used ? `${t.lastUsed} ${day.format(used)}` : t.neverUsed]),
        actions: [['elsewhere', t.elsewhere]],
    });
}

function pick(index) {
    const one = found[index];
    if (!one || engine.running) return;
    home.remember(one.folder);
    if (one.state === 'old') update();
    else begin();
}

/** "I already have her", from somebody the app offered a new one to. */
function have() {
    const ones = findHer(app.getPath('home'), likely());
    if (ones.length) meet(ones);
    else elsewhere();
}

async function elsewhere() {
    const picked = await dialog.showOpenDialog(window, { title: t.whereIsShe, defaultPath: app.getPath('home'), properties: ['openDirectory'] });
    if (picked.canceled || engine.running) return;
    const folder = inside(picked.filePaths[0]);
    if (!isHers(folder)) {
        await dialog.showMessageBox(window, { type: 'info', message: t.notThere, detail: t.notThereMore });
        return;
    }
    home.remember(folder);
    begin();
}

async function install() {
    if (engine.running) return;
    draw({ title: t.installing, text: t.slowInstall, steps: stepsOf([...INSTALL, ...WAKE], 'download'), star: t.star, began: Date.now() });
    waitedFor = true;
    const how = await engine.install(home.folder);
    if (how.stopped) return;
    if (how.code !== 0) return problem(t.failed, how.error, { folder: home.folder, whereLabel: t.where, changeLabel: t.change });
    await wake(screen);
}

async function update() {
    if (engine.running) return;
    // her files would change under her, and on windows they cannot even
    if (await isOn(home.folder)) {
        draw({ title: t.isOn, text: t.isOnMore, actions: [['update', t.again]] });
        return;
    }
    if (engine.running) return;
    draw({ title: t.updating, text: t.slow, began: Date.now() });
    const how = await engine.update(home.folder);
    if (how.stopped) return;
    if (how.code !== 0) return problem(t.failed, how.error);
    if (stateOf(home.folder) !== 'ready') return problem(t.failed, t.tooOld);
    await wake();
}

async function wake(going = null) {
    if (engine.running) return;
    her = { url: '', link: '', attached: false };
    home.remember(home.folder);
    if (!going) draw({ title: t.waking, steps: stepsOf(WAKE, 'config'), began: Date.now() });
    const how = await engine.wake(home.folder);
    if (how.stopped) return;
    if (how.code !== 0) return problem(t.stopped, how.error);
    // up already, started some other way: this app only shows her
    if (her.attached) return;
    // turned off from her page
    quitting = true;
    app.quit();
}

function problem(title, why, more = {}) {
    draw({
        title, problem: why || '', ...more,
        actions: [['again', t.again], ['log', t.showLog], ['help', t.help]],
    });
    show();
}

function showLog() {
    const hers = path.join(home.folder, 'data', 'run', 'bea.log');
    shell.showItemInFolder(existsSync(hers) ? hers : logFile());
}

async function choose() {
    const picked = await dialog.showOpenDialog(window, {
        title: t.choose, defaultPath: path.dirname(home.folder), properties: ['openDirectory', 'createDirectory'],
    });
    if (picked.canceled || engine.running) return;
    home.chosen = inside(picked.filePaths[0]);
    // an empty place is where she will go, and one with her in it is hers
    if (home.known) begin();
    else welcome();
}

async function restart() {
    if (her.attached) return;
    show();
    draw({ title: t.stopping, text: t.saving, began: Date.now() });
    await engine.stop();
    await wake();
}

const ASKED = {
    install, update, again: begin, choose, have, elsewhere, log: showLog,
    help: () => shell.openExternal(HELP), star: () => shell.openExternal(REPO),
};

ipcMain.handle('app', (event, what) => {
    // her dashboard runs in this window too, and has no business here
    if (event.senderFrame?.url !== PAGE_URL) return null;
    if (what === 'state') return screen;
    if (Object.hasOwn(ASKED, what)) ASKED[what]();
    else if (/^pick:\d+$/.test(what)) pick(Number(what.slice(5)));
    return null;
});

// --- leaving --------------------------------------------------------------------

app.on('before-quit', async (event) => {
    if (!engine?.running) return;
    event.preventDefault();
    if (quitting) return;
    quitting = true;
    if (screen.steps || screen.began || her.url) {
        draw({ title: t.stopping, text: her.url ? t.saving : '', began: Date.now() });
    }
    await engine.stop();
    app.exit(0);
});
app.on('activate', show);
app.on('window-all-closed', () => {});

// --- what a page may do ------------------------------------------------------------

function guard() {
    const hers = (url) => isHerPage(url, her.url);
    const allowed = new Set(['media', 'clipboard-sanitized-write', 'clipboard-read', 'fullscreen', 'notifications']);

    session.defaultSession.setPermissionRequestHandler(async (contents, permission, answer, details) => {
        if (!hers(details.requestingUrl) || !allowed.has(permission)) return answer(false);
        if (permission === 'media' && process.platform === 'darwin' && details.mediaTypes?.includes('audio')) {
            return answer(await systemPreferences.askForMediaAccess('microphone'));
        }
        return answer(true);
    });
    session.defaultSession.setPermissionCheckHandler((_contents, permission, origin) => hers(origin) && allowed.has(permission));

    app.on('web-contents-created', (_event, contents) => {
        contents.setWindowOpenHandler(({ url }) => {
            if (hers(url)) return { action: 'allow', overrideBrowserWindowOptions: { autoHideMenuBar: true, backgroundColor: '#08080a' } };
            if (goesOutside(url)) shell.openExternal(url);
            return { action: 'deny' };
        });
        contents.on('will-navigate', (event) => {
            if (hers(event.url)) return;
            event.preventDefault();
            if (goesOutside(event.url)) shell.openExternal(event.url);
        });
        contents.on('will-attach-webview', (event) => event.preventDefault());
        contents.on('context-menu', (_e, { isEditable, selectionText, editFlags }) => {
            const items = isEditable
                ? [{ role: 'cut', enabled: editFlags.canCut }, { role: 'copy', enabled: editFlags.canCopy },
                    { role: 'paste', enabled: editFlags.canPaste }, { type: 'separator' }, { role: 'selectAll' }]
                : selectionText.trim() ? [{ role: 'copy' }] : [];
            if (items.length) Menu.buildFromTemplate(items).popup({ window: BrowserWindow.fromWebContents(contents) });
        });
    });
}

// --- the menus ---------------------------------------------------------------------

function menu() {
    // without one a mac has no copy and paste either
    Menu.setApplicationMenu(Menu.buildFromTemplate([
        ...(process.platform === 'darwin' ? [{ role: 'appMenu' }] : []),
        { role: 'editMenu' }, { role: 'viewMenu' }, { role: 'windowMenu' },
    ]));
}

function makeTray() {
    const size = process.platform === 'win32' ? 16 : process.platform === 'darwin' ? 18 : 22;
    const picture = nativeImage.createFromPath(path.join(HERE, 'tray.png'));
    const icon = nativeImage.createEmpty();
    for (const scaleFactor of [1, 2]) {
        const side = size * scaleFactor;
        icon.addRepresentation({ scaleFactor, width: side, height: side, buffer: picture.resize({ width: side, height: side, quality: 'best' }).toPNG() });
    }
    tray = new Tray(icon);
    tray.setToolTip('Bea');
    tray.on('click', () => { if (process.platform !== 'darwin') show(); });
    const items = () => Menu.buildFromTemplate([
        { label: t.open, click: show },
        { type: 'separator' },
        { label: t.restart, enabled: Boolean(her.url) && !her.attached, click: restart },
        { label: t.folder, click: () => shell.openPath(home.folder) },
        { label: t.showLog, click: showLog },
        { type: 'separator' },
        { label: her.attached ? t.leave : t.quit, click: () => app.quit() },
    ]);
    // linux draws the menu it was last given, and tells nobody it was opened
    const refresh = () => tray.setContextMenu(items());
    refresh();
    engine.on('said', refresh);
}
