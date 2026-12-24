/** `Press <b>Create</b>.` as its pieces: plain words, and words inside a tag. */
export function pieces(text) {
    const found = [];
    let from = 0;
    for (const match of text.matchAll(/<(\w+)>(.*?)<\/\1>/gs)) {
        if (match.index > from) found.push({ text: text.slice(from, match.index) });
        found.push({ tag: match[1], text: match[2] });
        from = match.index + match[0].length;
    }
    if (from < text.length) found.push({ text: text.slice(from) });
    return found;
}
