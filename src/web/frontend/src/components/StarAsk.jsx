import { useEffect, useState } from 'react';
import { Star } from 'lucide-react';
import { LINKS } from '../lib/links';
import { closed, isTime, parse, settled } from '../lib/star';
import { useBrain } from '../state/BrainProvider';
import { useToast } from '../state/ToastProvider';
import { t } from '../i18n/index.js';
import { useLanguage } from '../i18n/useLanguage';

const KEY = 'bea.star';
// "don't ask again", from when this was a card at the bottom of the overview
const OLD_NEVER = 'bea.star.never';
// a page can stay open for weeks
const LOOK_EVERY = 60_000;

function read() {
    try {
        const kept = parse(localStorage.getItem(KEY));
        return localStorage.getItem(OLD_NEVER) ? settled(kept) : kept;
    } catch {
        return parse('');
    }
}

function store(kept) {
    try {
        localStorage.setItem(KEY, JSON.stringify(kept));
    } catch { /* a private window asks again next time */ }
}

/**
 * Asks for a GitHub star, once in a while, with a notice that waits for an answer.
 * When is decided in lib/star.js.
 */
export function StarAsk() {
    const { push, dismiss } = useToast();
    const { overview } = useBrain();
    const language = useLanguage();
    const lines = overview?.lines_said ?? 0;
    const [asking, setAsking] = useState(false);

    useEffect(() => {
        const look = () => setAsking(isTime(read(), lines, Date.now()));
        look();
        const timer = setInterval(look, LOOK_EVERY);
        // answered in another window, it is answered here too
        window.addEventListener('storage', look);
        return () => {
            clearInterval(timer);
            window.removeEventListener('storage', look);
        };
    }, [lines]);

    useEffect(() => {
        if (!asking) return undefined;
        const answer = (how) => () => { store(how(read())); setAsking(false); };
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
