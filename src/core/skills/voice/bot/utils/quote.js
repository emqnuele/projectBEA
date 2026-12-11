// the brain drops a message whose quote is too long, so it is cut here
const QUOTE_CHARS = 300;

function nameOf(names, users, id) {
    const user = users?.get(id);
    return names?.get(id)?.displayName || user?.globalName || user?.username;
}

function roleOf(message, id) {
    return message.mentions?.roles?.get(id)?.name || message.guild?.roles?.cache?.get(id)?.name;
}

function channelOf(message, id) {
    return message.mentions?.channels?.get(id)?.name
        || message.guild?.channels?.cache?.get(id)?.name
        || message.client?.channels?.cache?.get(id)?.name;
}

/**
 * A message as a person reads it: names where discord keeps ids, and `without` left out.
 *
 * Users, roles, channels and custom emoji all arrive as `<...>` codes. Read
 * raw, `<@&1180…>` is a number she cannot do anything with; read as `@mod`
 * it is somebody calling the moderators.
 */
function readable(message, without = '') {
    const names = message.mentions?.members;
    const users = message.mentions?.users;
    return (message.content || '')
        .replace(/<@!?(\d+)>/g, (raw, id) => {
            if (id === without) return '';
            const name = nameOf(names, users, id);
            return name ? `@${name}` : raw;
        })
        .replace(/<@&(\d+)>/g, (raw, id) => {
            const name = roleOf(message, id);
            return name ? `@${name}` : '@a role';
        })
        .replace(/<#(\d+)>/g, (raw, id) => {
            const name = channelOf(message, id);
            return name ? `#${name}` : '#a channel';
        })
        .replace(/<a?:(\w+):\d+>/g, ':$1:')
        .trim();
}

function snippet(text) {
    const flat = text.replace(/\s+/g, ' ').trim();
    return flat.length > QUOTE_CHARS ? `${flat.slice(0, QUOTE_CHARS - 1)}…` : flat;
}

module.exports = { readable, snippet, QUOTE_CHARS };
