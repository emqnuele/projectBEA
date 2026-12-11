// what the brain is handed of the pictures in a message: links it can fetch,
// already shrunk by discord's own media proxy so nobody moves a 10 MB photo
const MAX_PICTURES = 4;
const MAX_SIDE = 1280;

function isPicture(attachment) {
    const type = attachment?.contentType || '';
    if (type) return type.startsWith('image/');
    return /\.(png|jpe?g|webp|gif)$/i.test(attachment?.name || '');
}

/** The link to ask for: the proxy, scaled down when the picture is big. */
function sized(attachment) {
    const base = attachment.proxyURL || attachment.url;
    const { width, height } = attachment;
    if (!base || !width || !height || Math.max(width, height) <= MAX_SIDE) return base;
    const scale = MAX_SIDE / Math.max(width, height);
    const url = new URL(base);
    url.searchParams.set('width', String(Math.max(1, Math.round(width * scale))));
    url.searchParams.set('height', String(Math.max(1, Math.round(height * scale))));
    return url.toString();
}

/** The pictures attached to a message, oldest first, at most MAX_PICTURES. */
function pictures(message) {
    const out = [];
    for (const attachment of message.attachments?.values?.() || []) {
        if (!isPicture(attachment)) continue;
        out.push({ url: sized(attachment), name: attachment.name || '' });
        if (out.length >= MAX_PICTURES) break;
    }
    return out;
}

module.exports = { pictures, isPicture, sized, MAX_PICTURES, MAX_SIDE };
