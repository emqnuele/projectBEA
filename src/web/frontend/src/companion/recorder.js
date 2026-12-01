/** The browser half of recording a take: MediaRecorder does not produce WAV, so send what it made. */

const PREFERRED = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];

export const recordingType = () => PREFERRED.find((type) => MediaRecorder.isTypeSupported(type)) || '';

export function extensionFor(mimeType) {
    if (mimeType.includes('ogg')) return 'ogg';
    if (mimeType.includes('mp4')) return 'm4a';
    return 'webm';
}

/** Why this page cannot record, or null when it can try. */
export function micBlocked() {
    if (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
        return 'This page cannot reach a microphone. Open the dashboard on localhost or over https.';
    }
    return typeof MediaRecorder === 'undefined' ? 'This browser cannot record audio.' : null;
}

export async function openRecorder() {
    const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true },
    });
    const close = () => stream.getTracks().forEach((track) => track.stop());
    let recorder;
    try {
        const type = recordingType();
        recorder = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
        recorder.start();
    } catch (error) {
        close();
        throw error;
    }
    const chunks = [];
    recorder.ondataavailable = (event) => chunks.push(event.data);

    return {
        stop: () => new Promise((resolve) => {
            recorder.onstop = () => {
                close();
                const type = recorder.mimeType || 'audio/webm';
                resolve({ blob: new Blob(chunks, { type }), extension: extensionFor(type) });
            };
            recorder.stop();
        }),
        discard() {
            recorder.onstop = null;
            if (recorder.state !== 'inactive') recorder.stop();
            close();
        },
    };
}
