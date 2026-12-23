import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../../api';
import { MAX_TAKES, peaksOf, voiceSettings } from '../../lib/takes';

const BARS = 96;

const bytesOf = (base64) => Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));

/**
 * Takes of one line in the voices on the page, played in this browser.
 *
 * One sound at a time, and the newest request wins: somebody walking down a
 * list of voices wants the last one they touched, not all of them in turn.
 */
export function useStudio(config, providers) {
    const [text, setText] = useState(null);
    const [mood, setMood] = useState('');
    const [takes, setTakes] = useState([]);
    const [making, setMaking] = useState(null);
    const [error, setError] = useState('');
    const [playing, setPlaying] = useState(null);
    const sound = useRef(null);
    const asked = useRef(0);
    const kept = useRef([]);

    const stop = useCallback(() => {
        sound.current?.pause();
        sound.current = null;
        setPlaying(null);
    }, []);

    useEffect(() => () => {
        asked.current = -1;
        sound.current?.pause();
        kept.current.forEach((take) => URL.revokeObjectURL(take.url));
    }, []);

    const play = useCallback((take) => {
        sound.current?.pause();
        const audio = new Audio(take.url);
        sound.current = audio;
        audio.onended = () => { if (sound.current === audio) stop(); };
        audio.play().then(() => setPlaying({ id: take.id, audio })).catch(() => stop());
    }, [stop]);

    const keep = (next) => {
        next.slice(MAX_TAKES).forEach((take) => URL.revokeObjectURL(take.url));
        kept.current = next.slice(0, MAX_TAKES);
        setTakes(kept.current);
    };

    /** Renders `line` with the page's settings and `changes` over them. `key` says which button is busy. */
    const hear = async (line, changes = {}, key = 'line') => {
        const mine = asked.current + 1;
        asked.current = mine;
        const settings = { ...voiceSettings(config, providers), ...changes };
        stop();
        setError('');
        setMaking(key);
        try {
            const made = await api.takeVoice(line, settings, mood);
            if (asked.current !== mine) return;
            if (!made.ok) {
                setError(made.error);
                return;
            }
            const bytes = bytesOf(made.audio);
            const take = {
                id: mine, text: line, mood, settings, seconds: made.seconds, ms: made.ms, loaded_ms: made.loaded_ms,
                url: URL.createObjectURL(new Blob([bytes], { type: 'audio/wav' })), peaks: peaksOf(bytes, BARS),
            };
            keep([take, ...kept.current]);
            play(take);
        } catch (e) {
            if (asked.current === mine) setError(e.message);
        } finally {
            if (asked.current === mine) setMaking(null);
        }
    };

    const drop = (take) => {
        if (playing?.id === take.id) stop();
        URL.revokeObjectURL(take.url);
        keep(kept.current.filter((other) => other !== take));
    };

    return { text, setText, mood, setMood, takes, making, error, playing, play, stop, hear, drop };
}
