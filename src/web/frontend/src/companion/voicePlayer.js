/**
 * Her voice in this window: the socket, the sound output and the report back.
 *
 * Claiming is a click, because a browser stays silent until somebody asks it to
 * play, and because it moves her away from the engine's speakers. A lost socket
 * is claimed again; being told the voice went elsewhere is respected. The socket,
 * the audio context and the timers are passed in, so none of this needs a browser.
 */

import { parseFrame } from './voiceFrames.js';
import { createVoiceQueue } from './voiceQueue.js';

const TICK_MS = 50;
const RETRY_MS = 2000;
const OPEN = 1;
const CHIME_HZ = [660, 880];
const CHIME_NOTE_S = 0.12;
const CHIME_LEVEL = 0.12;

export function createVoicePlayer({ openSocket, createContext, onChange, timers = globalThis }) {
    let socket = null;
    let context = null;
    let output = null;
    let ticker = null;
    let retry = null;
    let wanted = false;
    let greet = false;
    let state = { status: 'off', muted: false, playing: false };

    const update = (patch) => {
        if (Object.keys(patch).every((key) => state[key] === patch[key])) return;
        state = { ...state, ...patch };
        onChange?.(state);
    };

    const say = (message) => {
        if (socket?.readyState === OPEN) socket.send(JSON.stringify(message));
    };

    const queue = createVoiceQueue({
        now: () => context.currentTime,
        report: say,
        schedule: (samples, rate, when) => {
            const buffer = context.createBuffer(1, samples.length, rate);
            buffer.copyToChannel(samples, 0);
            const source = context.createBufferSource();
            const fade = context.createGain();
            source.buffer = buffer;
            source.connect(fade);
            fade.connect(output);
            source.onended = tick;
            source.start(when);
            return {
                stop(ramp) {
                    const end = context.currentTime + ramp;
                    fade.gain.setValueAtTime(fade.gain.value, context.currentTime);
                    fade.gain.linearRampToValueAtTime(0, end);
                    source.stop(end);
                },
            };
        },
    });

    function tick() {
        queue.tick();
        update({ playing: queue.playing });
    }

    // she may not speak for a while, so a click that worked has to be heard to have worked
    const chime = () => CHIME_HZ.forEach((frequency, index) => {
        const start = context.currentTime + index * CHIME_NOTE_S;
        const tone = context.createOscillator();
        const fade = context.createGain();
        tone.frequency.value = frequency;
        fade.gain.setValueAtTime(CHIME_LEVEL, start);
        fade.gain.linearRampToValueAtTime(0, start + CHIME_NOTE_S);
        tone.connect(fade);
        fade.connect(output);
        tone.start(start);
        tone.stop(start + CHIME_NOTE_S);
    });

    const silence = () => {
        queue.clear();
        update({ playing: false });
    };

    const receive = (event) => {
        if (typeof event.data !== 'string') {
            const parsed = parseFrame(event.data);
            if (parsed) queue.audio(parsed.header, parsed.samples);
            tick();
            return;
        }
        let message;
        try {
            message = JSON.parse(event.data);
        } catch {
            return;
        }
        if (message.type === 'claimed') {
            if (greet) chime();
            greet = false;
            update({ status: 'here' });
        } else if (message.type === 'released') {
            wanted = false;
            silence();
            update({ status: 'elsewhere' });
        } else if (message.type === 'end') queue.end(message.utterance_id);
        else if (message.type === 'stop') queue.stop(message.utterance_id, message.ramp_ms);
        update({ playing: queue.playing });
    };

    const connect = () => {
        const next = openSocket();
        socket = next;
        next.binaryType = 'arraybuffer';
        next.onopen = () => say({ type: 'claim' });
        next.onmessage = receive;
        next.onclose = () => {
            if (socket !== next) return;
            socket = null;
            silence();
            if (!wanted) return;
            update({ status: 'connecting' });
            retry = timers.setTimeout(connect, RETRY_MS);
        };
    };

    const disconnect = () => {
        timers.clearTimeout(retry);
        const old = socket;
        socket = null;
        old?.close();
    };

    return {
        get state() {
            return state;
        },

        /** Must run from a click: the audio output only starts from one. */
        async claim() {
            wanted = true;
            if (!context) {
                context = createContext();
                output = context.createGain();
                output.gain.value = state.muted ? 0 : 1;
                output.connect(context.destination);
            }
            await context.resume();
            if (!wanted) return;
            if (context.state !== 'running') {
                wanted = false;
                update({ status: 'blocked' });
                return;
            }
            greet = true;
            ticker ??= timers.setInterval(tick, TICK_MS);
            if (socket?.readyState === OPEN) say({ type: 'claim' });
            else {
                disconnect();
                update({ status: 'connecting' });
                connect();
            }
        },

        release() {
            wanted = false;
            say({ type: 'release' });
            silence();
            disconnect();
            timers.clearInterval(ticker);
            ticker = null;
            context?.close();
            context = null;
            update({ status: 'off' });
        },

        mute(muted) {
            if (output) output.gain.value = muted ? 0 : 1;
            update({ muted });
        },
    };
}
