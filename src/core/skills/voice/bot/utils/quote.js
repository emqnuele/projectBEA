// the brain drops a message whose quote is too long, so it is cut here
const QUOTE_CHARS = 300;

/** A message as a person reads it: names where discord keeps ids, and `without` left out. */
function readable(message, without = '') {
    const names = message.mentions?.members;
    const users = message.mentions?.users;
    return (message.content || '')
        .replace(/<@!?(\d+)>/g, (raw, id) => {
            if (id === without) return '';
            const user = users?.get(id);
            const name = names?.get(id)?.displayName || user?.globalName || user?.username;
            return name ? `@${name}` : raw;
        })
        .trim();
}

function snippet(text) {
    const flat = text.replace(/\s+/g, ' ').trim();
    return flat.length > QUOTE_CHARS ? `${flat.slice(0, QUOTE_CHARS - 1)}…` : flat;
}

module.exports = { readable, snippet, QUOTE_CHARS };
