import { NAV, SETTINGS_GROUPS, SETTINGS_SECTIONS } from './nav.js';
import { Settings } from 'lucide-react';
import { docsPage } from './links.js';
import { t } from '../i18n/index.js';

const SETTINGS = { get label() { return t('common.settings'); }, to: '/dashboard/settings', icon: Settings, get hint() { return t('wayfinding.everythingSheCanBeTold'); } };
const OVERVIEW = NAV.find((n) => n.to === '/dashboard');
// where she is, and where every way back ends
const HOME = NAV.find((n) => n.to === '/dashboard/companion');

// the memory screen's sections, each its own address
const MEMORY_SECTIONS = {
    get people() { return t('common.people'); }, get roster() { return t('wayfinding.everyoneMet'); }, get notebook() { return t('wayfinding.notebook'); }, get recall() { return t('common.recall'); },
    get herself() { return t('wayfinding.herself'); }, get agenda() { return t('common.intentions'); }, get mind() { return t('common.rightNow'); },
};

/**
 * Where a path is in the dashboard: the trail from the top to it, the screen
 * one level up, its docs page and the screens related to it.
 *
 * The top bar reads this on every screen, so a person always sees where they
 * are, has a way back up, and is one click from the page that explains it.
 */
export function whereAmI(pathname) {
    const path = pathname.replace(/\/+$/, '') || '/dashboard';
    const parts = path.split('/').filter(Boolean); // ['dashboard', 'settings', 'world']
    const [, area, detail, item] = parts;

    if (!area) return place([OVERVIEW], OVERVIEW);

    if (area === 'settings') {
        const section = SETTINGS_SECTIONS.find((s) => s.id === detail);
        if (!section) return place([SETTINGS], { ...SETTINGS, docs: 'configuration' });
        const group = SETTINGS_GROUPS.find((g) => g.sections.includes(section));
        return place(
            [SETTINGS, { label: section.label, to: `${SETTINGS.to}/${section.id}`, icon: section.icon, group: group?.label }],
            section,
        );
    }

    if (area === 'conversations') {
        const companion = NAV.find((n) => n.to === '/dashboard/companion');
        return place([companion, { label: t('wayfinding.savedConversation'), to: path }], companion);
    }

    if (area === 'onboarding') {
        return place([HOME, { label: t('wayfinding.setHerUp'), to: path }], { docs: 'setup' });
    }

    const page = NAV.find((n) => n.to === `/dashboard/${area}`);
    if (!page) return place([HOME], HOME);
    if (area === 'skills' && detail === 'discord') {
        return place([page, { label: 'Discord', to: path }], { docs: 'skills/discord' });
    }
    if (detail && area === 'dreams') return place([page, { label: t('wayfinding.oneNight'), to: path }], page);
    if (area === 'memory' && detail === 'people' && item) {
        return place([page, { label: t('wayfinding.onePerson'), to: path }], page);
    }
    if (area === 'memory' && detail && MEMORY_SECTIONS[detail]) {
        return place([page, { label: MEMORY_SECTIONS[detail], to: path }], page);
    }
    return place([page], page);
}

function place(trail, source) {
    const crumbs = trail.map(({ label, to, icon, hint, group }) => ({ label, to, icon, hint, group }));
    return {
        trail: crumbs,
        here: crumbs[crumbs.length - 1],
        // one level up; the companion screen is the top and has none
        up: crumbs.length > 1 ? crumbs[crumbs.length - 2].to : (crumbs[0].to === HOME.to ? null : HOME.to),
        docs: docsPage(source?.docs ?? ''),
        related: source?.related || [],
    };
}

/**
 * The settings sections a query names, best first: a section whose name starts
 * with it, then one whose name has it, then one that only mentions it.
 * Every word must be found, so "obs link" finds Access and not every section
 * that says "link".
 */
export function searchSettings(query) {
    const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    if (words.length === 0) return SETTINGS_SECTIONS;
    const scored = [];
    for (const group of SETTINGS_GROUPS) {
        for (const section of group.sections) {
            const label = section.label.toLowerCase();
            const text = [label, section.hint, section.keywords, group.label, section.id].join(' ').toLowerCase();
            if (!words.every((word) => text.includes(word))) continue;
            const score = label.startsWith(words[0]) ? 0 : label.includes(words[0]) ? 1 : 2;
            scored.push({ section, score });
        }
    }
    return scored.sort((a, b) => a.score - b.score).map(({ section }) => section);
}

/** The section before and after this one, in the order the menu lists them. */
export function neighbours(id) {
    const index = SETTINGS_SECTIONS.findIndex((s) => s.id === id);
    if (index < 0) return { previous: null, next: null };
    return {
        previous: SETTINGS_SECTIONS[index - 1] || null,
        next: SETTINGS_SECTIONS[index + 1] || null,
    };
}
