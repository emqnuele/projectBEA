/**
 * One binary frame of her voice: [uint32 header length][header json][s16le pcm].
 *
 * The mirror of `src/core/expression/wire.py`. Anything that does not add up is
 * refused rather than played, since a wrong rate or a cut frame is noise.
 */

const MAX_HEADER = 4096;

export function parseFrame(buffer) {
    if (!(buffer instanceof ArrayBuffer) || buffer.byteLength < 4) return null;
    const size = new DataView(buffer).getUint32(0, false);
    if (size === 0 || size > MAX_HEADER || 4 + size > buffer.byteLength) return null;

    let header;
    try {
        header = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, size)));
    } catch {
        return null;
    }
    const rate = header?.sample_rate;
    if (header?.type !== 'audio' || typeof header.utterance_id !== 'string'
        || !Number.isInteger(rate) || rate < 3000 || rate > 192000) {
        return null;
    }

    const bytes = buffer.byteLength - 4 - size;
    if (bytes === 0 || bytes % 2 !== 0) return null;

    // the pcm starts wherever the header ended, so it is read byte pair by byte pair
    const view = new DataView(buffer, 4 + size);
    const samples = new Float32Array(bytes / 2);
    for (let i = 0; i < samples.length; i += 1) samples[i] = view.getInt16(i * 2, true) / 32768;

    return { header, samples };
}
