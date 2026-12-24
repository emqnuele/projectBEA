/** A token copied whole: three parts and two dots, whatever came along with it. */
export function wholeToken(text) {
    return /[\w-]{20,}\.[\w-]{4,}\.[\w-]{20,}/.test(text || '');
}

/** Where she is on her way to a server, as the lines the page shows. */
export function discordProgress({ state, bot, servers = [], trouble }) {
    const online = state === 'online';
    return [
        { id: 'bot', label: bot ? `Her bot is called ${bot.name}` : 'Her bot', done: Boolean(bot), working: !bot && !trouble },
        {
            id: 'online',
            label: online ? 'She is online' : state === 'preparing' ? 'Getting what she needs for Discord' : 'Going online',
            note: state === 'preparing' ? 'About 150 MB, the first time only. You can go on meanwhile.' : '',
            done: online,
            working: state === 'preparing' || state === 'starting',
        },
        {
            id: 'server',
            label: servers.length ? `She is in ${listed(servers)}` : 'She is not in a server yet',
            done: servers.length > 0,
            working: false,
        },
    ];
}

function listed(names) {
    if (names.length <= 3) return names.join(', ');
    return `${names.slice(0, 2).join(', ')} and ${names.length - 2} more`;
}
