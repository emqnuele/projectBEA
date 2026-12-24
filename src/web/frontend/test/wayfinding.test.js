/**
 * Finding your way around the dashboard.
 *
 * Every screen says where it is, has a way back up and a link to the page of
 * the docs that explains it; settings can be found by what they are about,
 * not only by the name somebody gave their section.
 */

import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { LINKS, docsPage } from '../src/lib/links.js';
import { NAV, SETTINGS_SECTIONS } from '../src/lib/nav.js';
import { neighbours, searchSettings, whereAmI } from '../src/lib/wayfinding.js';

describe('where am I', () => {
    it('the screen she is on is the top, with nowhere further up', () => {
        assert.equal(whereAmI('/dashboard/companion').up, null);
    });

    it('the overview opens the docs from their first page', () => {
        const here = whereAmI('/dashboard');

        assert.deepEqual(here.trail.map((c) => c.label), ['Overview']);
        assert.equal(here.up, '/dashboard/companion');
        assert.equal(here.docs, LINKS.docs);
    });

    it('a page goes back up to her and opens its own docs page', () => {
        const here = whereAmI('/dashboard/memory');

        assert.deepEqual(here.trail.map((c) => c.label), ['Memory']);
        assert.equal(here.up, '/dashboard/companion');
        assert.equal(here.docs, docsPage('skills/memory'));
    });

    it('a settings section names itself under Settings, which is one level up', () => {
        const here = whereAmI('/dashboard/settings/world/');

        assert.deepEqual(here.trail.map((c) => c.label), ['Settings', 'Minecraft']);
        assert.equal(here.up, '/dashboard/settings');
        assert.equal(here.docs, docsPage('skills/minecraft'));
    });

    it('the Minecraft section links to the newest mod, wherever it is published', () => {
        const { related } = whereAmI('/dashboard/settings/world');

        assert.ok(related.some((link) => link.href === LINKS.modLatest));
    });

    it('a saved conversation goes back up to the companion', () => {
        const here = whereAmI('/dashboard/conversations/abc');

        assert.equal(here.up, '/dashboard/companion');
    });

    it('a path it does not know is treated as the screen she is on', () => {
        assert.deepEqual(whereAmI('/dashboard/nowhere').trail.map((c) => c.label), ['Companion']);
    });
});

describe('the map itself', () => {
    it('every page and every settings section has an icon and a docs page', () => {
        for (const item of [...NAV, ...SETTINGS_SECTIONS]) {
            assert.ok(item.icon, `${item.label} has no icon`);
            assert.equal(typeof item.docs, 'string', `${item.label} has no docs page`);
        }
    });

    it('every related link goes somewhere that exists', () => {
        const pages = new Set([
            ...NAV.map((n) => n.to),
            '/dashboard/settings',
            ...SETTINGS_SECTIONS.map((s) => `/dashboard/settings/${s.id}`),
        ]);
        for (const item of [...NAV, ...SETTINGS_SECTIONS]) {
            for (const link of item.related || []) {
                if (link.href) assert.ok(link.href.startsWith('https://'), link.href);
                else assert.ok(pages.has(link.to), `${item.label} links to ${link.to}`);
            }
        }
    });
});

describe('searching settings', () => {
    it('finds a section by what it is about, not only by its name', () => {
        assert.equal(searchSettings('obs link')[0].id, 'access');
        assert.equal(searchSettings('api key')[0].id, 'engine');
        assert.equal(searchSettings('modrinth')[0].id, 'world');
    });

    it('puts a section whose name starts with the query first', () => {
        assert.equal(searchSettings('voice')[0].id, 'voice');
    });

    it('nothing typed is everything, nonsense is nothing', () => {
        assert.equal(searchSettings('  ').length, SETTINGS_SECTIONS.length);
        assert.deepEqual(searchSettings('zzqx'), []);
    });
});

describe('moving between sections', () => {
    it('the first has no previous and the last no next', () => {
        const first = SETTINGS_SECTIONS[0].id;
        const last = SETTINGS_SECTIONS[SETTINGS_SECTIONS.length - 1].id;

        assert.equal(neighbours(first).previous, null);
        assert.equal(neighbours(last).next, null);
        assert.equal(neighbours(first).next.id, SETTINGS_SECTIONS[1].id);
    });
});

it('a person and a memory section sit under the memory screen', () => {
    const person = whereAmI('/dashboard/memory/people/abc');
    assert.deepEqual(person.trail.map((c) => c.label), ['Memory', 'One person']);
    assert.equal(person.up, '/dashboard/memory');
    const notebook = whereAmI('/dashboard/memory/notebook');
    assert.deepEqual(notebook.trail.map((c) => c.label), ['Memory', 'Notebook']);
});
