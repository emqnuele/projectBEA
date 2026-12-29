import { useCallback, useEffect, useState } from 'react';
import { api, last } from '../api';

const BODY_EVERY = 10000;

/** What the stage says about her body, and a way to ask again right after changing it. */
export function useStageConfig() {
    const [config, setConfig] = useState(() => last(() => api.stageConfig()) ?? null);
    const refresh = useCallback(() => api.stageConfig().then(setConfig).catch(() => {}), []);

    useEffect(() => {
        refresh();
        const timer = setInterval(refresh, BODY_EVERY);
        window.addEventListener('focus', refresh);
        return () => {
            clearInterval(timer);
            window.removeEventListener('focus', refresh);
        };
    }, [refresh]);

    return [config, refresh];
}
