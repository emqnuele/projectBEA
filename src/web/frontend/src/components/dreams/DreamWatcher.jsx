import { useEffect, useRef, useState } from 'react';
import { api } from '../../api';
import { summaryOf } from '../../lib/dreams';
import { useDreamEvent } from '../../hooks/useDreams';
import { useToast } from '../../state/ToastProvider';
import { t } from '../../i18n/index.js';

/** Says what came of a dream when it ends, whatever page is open. */
export function DreamWatcher() {
    const event = useDreamEvent();
    const { success } = useToast();
    const [openedAt] = useState(() => Date.now() / 1000);
    const told = useRef(0);

    useEffect(() => {
        const { kind, dream } = event?.metadata || {};
        // the feed replays what happened before this window opened
        if (kind !== 'done' || event.timestamp < openedAt || told.current === dream) return;
        told.current = dream;
        api.dream(dream)
            .then((d) => success(t('dreamWatcher.sheWokeUp'), summaryOf(d)))
            .catch(() => { /* the dream page still has it */ });
    }, [event, success, openedAt]);

    return null;
}
