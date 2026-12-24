import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { useVAD } from '../hooks/useVAD';
import { useToast } from '../state/ToastProvider';
import { isAttending } from './presence';
import { createPushToTalk } from './pushToTalk';
import { micBlocked, openRecorder } from './recorder';
import { t } from '../i18n/index.js';

/** Both ways of talking to her: holding a button, or just talking. */
export function useMic({ onTake, speaking, onInterrupt }) {
    const toast = useToast();
    const [status, setStatus] = useState('idle');
    const [handsFree, setHandsFree] = useState(false);
    const [talkOver, setTalkOver] = useState(false);

    // the microphone outlives renders, so what it calls into is read at the time of calling
    const latest = useRef({});
    useEffect(() => { latest.current = { onTake, speaking, onInterrupt, talkOver, toast }; });

    const machine = useRef(null);
    const pushToTalk = useCallback(() => {
        machine.current ??= createPushToTalk({
            open: openRecorder,
            onTake: ({ blob, extension }) => latest.current.onTake(blob, extension),
            onChange: setStatus,
            onError: (error) => latest.current.toast.error(t('useMic.noMicrophone'), error.message || t('useMic.theBrowserRefusedAccessTo')),
        });
        return machine.current;
    }, []);
    useEffect(() => () => machine.current?.cancel(), []);

    const onSpeechStart = useCallback(() => {
        const now = latest.current;
        if (now.speaking && now.talkOver) now.onInterrupt();
    }, []);
    const onSpeechEnd = useCallback((blob, extension) => latest.current.onTake(blob, extension), []);
    const { startVAD, stopVAD, isSpeaking, volume, recordingStatus } = useVAD({ onSpeechStart, onSpeechEnd });

    useEffect(() => {
        if (handsFree) startVAD(); else stopVAD();
    }, [handsFree, startVAD, stopVAD]);

    useEffect(() => {
        if (recordingStatus !== 'error') return;
        setHandsFree(false);
        latest.current.toast.error(t('useMic.noMicrophone'), t('useMic.handsFreeCouldNotOpen'));
    }, [recordingStatus]);

    const press = useCallback(() => {
        const now = latest.current;
        if (now.speaking) now.onInterrupt();
        pushToTalk().press();
    }, [pushToTalk]);

    const attending = isAttending({ holding: status === 'recording', voiceHeard: isSpeaking, speaking, talkOver });
    useEffect(() => {
        if (!attending) return undefined;
        // only a face: losing it is not worth a message
        api.listening(true).catch(() => {});
        return () => { api.listening(false).catch(() => {}); };
    }, [attending]);

    return {
        blocked: micBlocked(),
        status,
        press,
        release: useCallback(() => machine.current?.release(), []),
        cancel: useCallback(() => machine.current?.cancel(), []),
        handsFree,
        toggleHandsFree: useCallback(() => setHandsFree((on) => !on), []),
        talkOver,
        setTalkOver,
        hearing: status === 'recording' || isSpeaking,
        volume,
    };
}
