import { api, warm } from '../api';
import { PageLoading } from '../components/PageLoading';
import { page } from '../lib/page';

export const WelcomePage = page(() => import('./WelcomePage'));
export const HomePage = page(() => import('./HomePage'), PageLoading);
export const CompanionPage = page(() => import('./CompanionPage'), PageLoading);
export const ConversationPage = page(() => import('./ConversationPage'), PageLoading);
export const PlanPage = page(() => import('./PlanPage'), PageLoading);
export const ActivityPage = page(() => import('./ActivityPage'), PageLoading);
export const UsagePage = page(() => import('./UsagePage'), PageLoading);
export const MemoryPage = page(() => import('./MemoryPage'), PageLoading);
export const PersonPage = page(() => import('./PersonPage'), PageLoading);
export const DreamsPage = page(() => import('./DreamsPage'), PageLoading);
export const SkillsPage = page(() => import('./SkillsPage'), PageLoading);
export const DiscordPage = page(() => import('./DiscordPage'), PageLoading);
export const SettingsPage = page(() => import('./SettingsPage'), PageLoading);
export const MaintenancePage = page(() => import('./MaintenancePage'), PageLoading);
export const OnboardingPage = page(() => import('./OnboardingPage'), PageLoading);

/** The pages of the menu, and what each asks for first. The order is the one they are sent for in. */
const PAGES = [
    ['/dashboard/companion', CompanionPage, [() => api.history(), () => api.stageConfig(), () => api.audioDevices()]],
    ['/dashboard/skills', SkillsPage, [() => api.skills(), () => api.use()]],
    ['/dashboard/plan', PlanPage, [() => api.plan(), () => api.skills()]],
    ['/dashboard/memory', MemoryPage, [() => api.memoryOverview(), () => api.agenda(), () => api.people()]],
    ['/dashboard/dreams', DreamsPage, [() => api.dreams({ limit: 30 })]],
    ['/dashboard/settings', SettingsPage, [() => api.config(), () => api.secrets(), () => api.audioDevices()]],
    ['/dashboard/activity', ActivityPage, []],
    ['/dashboard/usage', UsagePage, [() => api.usage(24)]],
    ['/dashboard/maintenance', MaintenancePage, [() => api.system(), () => api.doctor()]],
    ['/dashboard/memory/people', PersonPage, []],
    ['/dashboard/conversations', ConversationPage, []],
    ['/dashboard/skills/discord', DiscordPage, []],
    ['/dashboard/onboarding', OnboardingPage, []],
    ['/dashboard', HomePage, [() => api.usage(24), () => api.dreams({ limit: 1 }), () => api.onboarding()]],
];

const find = (path) => PAGES.filter(([at]) => path === at || path.startsWith(`${at}/`))
    .sort((a, b) => b[0].length - a[0].length)[0];

/** The code of the page at this address, while the rest of the app is still starting. */
export const sendFor = (path) => find(path)?.[1].preload();

/** Somebody is about to open it: a mouse is over a link for longer than an answer takes. */
export function comingTo(path) {
    const [, Page, asks] = find(path) || [];
    Page?.preload();
    asks?.forEach(warm);
}

const idle = (most) => new Promise((resolve) => {
    (window.requestIdleCallback || ((run) => setTimeout(run, 200)))(resolve, { timeout: most });
});

/** Every other page, one at a time, while nobody waits for anything. Not for who counts megabytes. */
export async function sendForTheRest() {
    if (navigator.connection?.saveData) return;
    // the code of all of them weighs less than one picture, and without it a click waits
    for (const [, Page] of PAGES) {
        await idle(300);
        await Page.preload();
    }
    for (const [, , asks] of PAGES) {
        await idle(2000);
        asks.forEach(warm);
    }
}
