/** What she is doing as this window sees it: one answer, used by the light and the words. */

export function presenceOf({ offline, asleep, hearing, speaking, thinking, handsFree }) {
    if (offline) return { key: 'offline', line: 'Not connected', light: 0 };
    if (asleep) return { key: 'asleep', line: 'Asleep', light: 0.18 };
    if (hearing) return { key: 'hearing', line: 'Listening to you', light: 0.75 };
    if (speaking) return { key: 'speaking', line: 'Talking', light: 1 };
    if (thinking) return { key: 'thinking', line: 'Thinking', light: 0.55 };
    return { key: 'here', line: handsFree ? 'Listening' : 'Here with you', light: 0.38 };
}

/** Whether she should look like she is hearing you. Her own voice reaching an open mic is not you. */
export function isAttending({ holding, voiceHeard, speaking, talkOver }) {
    return holding || (voiceHeard && (!speaking || talkOver));
}
