import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { goesOutside, isHerPage, originOf } from '../src/address.js';
import { chosenFor, Home, inside, stateOf } from '../src/home.js';
import { LANGUAGES, languageOf, textsFor } from '../src/texts.js';

function user(t) {
    const folder = mkdtempSync(path.join(tmpdir(), 'bea-app-'));
    t.after(() => rmSync(folder, { recursive: true, force: true }));
    return folder;
}

function put(folder) {
    mkdirSync(folder, { recursive: true });
    writeFileSync(path.join(folder, 'pyproject.toml'), '[project]\nname = "projectbea"\n');
}

test('what is in her folder decides what happens next', (t) => {
    const folder = path.join(user(t), 'projectBEA');
    assert.equal(stateOf(folder), 'missing');
    put(folder);
    assert.equal(stateOf(folder), 'unfinished');
    mkdirSync(path.join(folder, '.venv'));
    assert.equal(stateOf(folder), 'old');
    mkdirSync(path.join(folder, 'src'));
    writeFileSync(path.join(folder, 'src', 'desktop.py'), '');
    assert.equal(stateOf(folder), 'ready');
});

test('whoever installed her from the terminal finds her here', (t) => {
    const folder = user(t);
    const home = new Home(path.join(folder, 'app', 'home.json'), folder, {});
    assert.equal(home.folder, path.join(folder, 'projectBEA'));
});

test('the folder she was put in is remembered, and a broken file is not the end', (t) => {
    const folder = user(t);
    const file = path.join(folder, 'app', 'home.json');
    new Home(file, folder, {}).remember(path.join(folder, 'elsewhere'));
    assert.equal(new Home(file, folder, {}).folder, path.join(folder, 'elsewhere'));
    writeFileSync(file, '{');
    assert.equal(new Home(file, folder, {}).folder, path.join(folder, 'projectBEA'));
});

test('choosing a folder never spills her into it, and choosing hers finds her', (t) => {
    const folder = user(t);
    assert.equal(inside(folder), path.join(folder, 'projectBEA'));
    put(folder);
    assert.equal(inside(folder), folder);
});

test('only her own page is hers', () => {
    const origin = originOf('http://127.0.0.1:8001');
    assert.ok(isHerPage('http://127.0.0.1:8001/settings#x', origin));
    assert.ok(!isHerPage('http://127.0.0.1:8000/', origin));
    assert.ok(!isHerPage('http://127.0.0.1:8001.example.com/', origin));
    assert.ok(!isHerPage('http://127.0.0.1:8001/', ''));
    assert.equal(originOf('https://example.com'), '');
    assert.equal(originOf('file:///etc/passwd'), '');
});

test('a link is handed to the system only when it is one', () => {
    assert.ok(goesOutside('https://projectbea.emqnuele.dev'));
    for (const url of ['file:///C:/Windows/System32/calc.exe', 'ms-settings:', 'javascript:alert(1)', 'nothing']) {
        assert.ok(!goesOutside(url), url);
    }
});

test('every language says everything', () => {
    for (const [code, texts] of Object.entries(LANGUAGES)) {
        assert.deepEqual(Object.keys(texts).sort(), Object.keys(LANGUAGES.en).sort(), code);
    }
});

test('a language is known by its first letters, and one the app does not speak is English', () => {
    assert.equal(textsFor('it-IT'), LANGUAGES.it);
    assert.equal(textsFor('zh-Hant-TW'), LANGUAGES.zh);
    assert.equal(languageOf('ja_JP'), 'ja');
    assert.equal(languageOf('ru'), 'en');
    assert.equal(languageOf(''), 'en');
});

test('the app speaks english until she is given a language', (t) => {
    const folder = mkdtempSync(path.join(tmpdir(), 'bea-language-'));
    t.after(() => rmSync(folder, { recursive: true, force: true }));
    const spoken = () => textsFor(chosenFor(folder));
    assert.equal(spoken(), LANGUAGES.en);
    for (const [config, texts] of [['{"language": "auto"}', 'en'], ['{"language": "it"}', 'it'], ['{"language": "ja"}', 'ja'], ['{"language": "ru"}', 'en'], ['{', 'en']]) {
        writeFileSync(path.join(folder, 'config.json'), config);
        assert.equal(spoken(), LANGUAGES[texts], config);
    }
});
