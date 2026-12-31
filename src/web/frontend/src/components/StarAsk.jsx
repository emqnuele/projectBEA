import { useEffect, useRef, useState } from 'react';
import { Star } from 'lucide-react';
import { LINKS } from '../lib/links';
import { closed, heardHer, isMoment, isTime, parse, settled, shown, usedToday } from '../lib/star';
import { useBrain } from '../state/BrainProvider';
import { useToast } from '../state/ToastProvider';
import { useUpdate } from '../state/UpdateProvider';
import { t } from '../i18n/index.js';
import { useLanguage } from '../i18n/useLanguage';

const KEY = 'bea.star';
// "don't ask again", from when this was a card at the bottom of the overview
const OLD_NEVER = 'bea.star.never';
const LOOK_EVERY = 2000;

function read() {
    try {
        const kept = parse(localStorage.getItem(KEY));
        return localStorage.getItem(OLD_NEVER) ? settled(kept) : kept;
    } catch {
        return parse('');
    }
}

function change(how) {
    const before = read();
    const after = how(before);
    if (after === before) return;
    try {
        localStorage.setItem(KEY, JSON.stringify(after));
    } catch { /* a private window keeps nothing, and is never asked */ }
}

/**
 * Asks for a GitHub star, once in a while, with a notice that waits for an answer.
 * When is decided in lib/star.js.
 */
export function StarAsk() {
    const { push, dismiss } = useToast();
    const { connection, isSpeaking, isSleeping, isMovingMemory, thinking, subscribeTalk } = useBrain();
    const { running, restartRequired } = useUpdate();
    const language = useLanguage();
    const [asking, setAsking] = useState(false);

    const busy = useRef(true);
    useEffect(() => {
        busy.current = connection !== 'online' || running || restartRequired
            || isSpeaking || isSleeping || isMovingMemory || Boolean(thinking);
    });

    useEffect(() => {
        const openedAt = Date.now();
        let saidAt = 0;
        const stopListening = subscribeTalk((event) => {
            if (event.phase !== 'said') return;
            saidAt = Date.now();
            change(heardHer);
        });
        const look = () => {
            if (document.hidden) return;
            const now = Date.now();
            change((kept) => usedToday(kept, now));
            const kept = read();
            if (!isTime(kept, now)) return setAsking(false);
            if (kept.open ? !busy.current : isMoment({ busy: busy.current, saidAt, openedAt }, now)) {
                if (!kept.open) change(shown);
                setAsking(true);
            }
        };
        // answered in another window, it is answered here too
        const elsewhere = (event) => { if (event.key === KEY && !read().open) setAsking(false); };
        const timer = setInterval(look, LOOK_EVERY);
        window.addEventListener('storage', elsewhere);
        return () => {
            stopListening();
            clearInterval(timer);
            window.removeEventListener('storage', elsewhere);
        };
    }, [subscribeTalk]);

    useEffect(() => {
        if (!asking) return undefined;
        const answer = (how) => () => { change(how); setAsking(false); };
        const id = push({
            sticky: true,
            icon: Star,
            color: 'var(--vital)',
            title: t('starNudge.enjoyingHerStarTheRepo'),
            detail: t('starNudge.itIsFreeItTakes'),
            onClose: answer((kept) => closed(kept, Date.now())),
            actions: [
                { label: t('starNudge.starOnGithub'), href: LINKS.repo, onClick: answer(settled) },
                { label: t('starNudge.dontAskAgain'), onClick: answer(settled) },
            ],
        });
        return () => dismiss(id);
    }, [asking, language, push, dismiss]);

    return null;
}
