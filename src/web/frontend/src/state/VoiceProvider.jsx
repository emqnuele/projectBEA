import React, { createContext, useContext, useEffect, useMemo, useState } from 'react';
import { openSocket } from '../api';
import { createVoicePlayer } from '../companion/voicePlayer';

const VoiceContext = createContext(null);

export function useVoice() {
    const value = useContext(VoiceContext);
    if (!value) throw new Error('useVoice must be used inside <VoiceProvider>');
    return value;
}

const AudioContextClass = typeof window === 'undefined' ? null : window.AudioContext || window.webkitAudioContext;

/** Held above the pages, so moving around the dashboard does not drop her voice. */
export function VoiceProvider({ children }) {
    const [state, setState] = useState({ status: 'off', muted: false, playing: false });
    const [player] = useState(() => createVoicePlayer({
        openSocket: () => openSocket('/companion/voice'),
        createContext: () => new AudioContextClass(),
        onChange: setState,
    }));

    useEffect(() => () => player.release(), [player]);

    const value = useMemo(() => ({
        ...state,
        supported: Boolean(AudioContextClass),
        claim: () => player.claim(),
        release: () => player.release(),
        mute: (muted) => player.mute(muted),
    }), [state, player]);

    return <VoiceContext.Provider value={value}>{children}</VoiceContext.Provider>;
}
