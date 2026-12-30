import { t } from '../i18n/index.js';

/** What she is doing as this window sees it: one answer, used by the light and the words. */

export function presenceOf({ offline, moving, asleep, hearing, speaking, thinking, handsFree }) {
    if (offline) return { key: 'offline', line: t('presence.notConnected'), light: 0 };
    if (moving) return { key: 'moving', line: t('memoryBanner.movingHerMemory'), light: 0.18 };
    if (asleep) return { key: 'asleep', line: t('presence.asleep'), light: 0.18 };
    if (hearing) return { key: 'hearing', line: t('presence.listeningToYou'), light: 0.75 };
    if (speaking) return { key: 'speaking', line: t('common.talking'), light: 1 };
    if (thinking) return { key: 'thinking', line: t('common.thinking'), light: 0.55 };
    return { key: 'here', line: handsFree ? t('common.listening') : t('presence.hereWithYou'), light: 0.38 };
}

/** Whether she should look like she is hearing you. Her own voice reaching an open mic is not you. */
export function isAttending({ holding, voiceHeard, speaking, talkOver }) {
    return holding || (voiceHeard && (!speaking || talkOver));
}
