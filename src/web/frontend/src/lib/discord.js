import { t } from '../i18n/index.js';

/** A token copied whole: three parts and two dots, whatever came along with it. */
export function wholeToken(text) {
    return /[\w-]{20,}\.[\w-]{4,}\.[\w-]{20,}/.test(text || '');
}

/** Where she is on her way to a server, as the lines the page shows. */
export function discordProgress({ state, bot, servers = [], trouble }) {
    const online = state === 'online';
    return [
        { id: 'bot', label: bot ? t('discord.herBotIsCalled', { name: bot.name }) : t('discord.herBot'), done: Boolean(bot), working: !bot && !trouble },
        {
            id: 'online',
            label: online ? t('discord.sheIsOnline') : state === 'preparing' ? t('discord.gettingWhatSheNeedsFor') : t('discord.goingOnline'),
            note: state === 'preparing' ? t('discord.about150MbTheFirst') : '',
            done: online,
            working: state === 'preparing' || state === 'starting',
        },
        {
            id: 'server',
            label: servers.length ? t('discord.sheIsIn', { servers: listed(servers) }) : t('discord.sheIsNotInA'),
            done: servers.length > 0,
            working: false,
        },
    ];
}

function listed(names) {
    if (names.length <= 3) return names.join(', ');
    return t('discord.andMore', { names: names.slice(0, 2).join(', '), more: names.length - 2 });
}
