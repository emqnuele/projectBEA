import { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import { useDialog } from './DialogProvider';
import { useToast } from './ToastProvider';

const LOOK_EVERY = 1000;
// new packages may be installed on the way back up
const GIVE_UP_AFTER = 5 * 60 * 1000;

const wait = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });

/** Waits until the engine that answers is not the one that was asked to go. */
async function comeBack(before) {
    const until = Date.now() + GIVE_UP_AFTER;
    while (Date.now() < until) {
        await wait(LOOK_EVERY);
        const status = await api.status().catch(() => null);
        if (status && status.uptime < before) return true;
    }
    return false;
}

/** Turning her off, and off and on again, from the page. */
export function usePower() {
    const dialog = useDialog();
    const toast = useToast();
    const [can, setCan] = useState({ can_restart: false, can_stop: false });
    const [busy, setBusy] = useState('');

    useEffect(() => {
        let current = true;
        api.system().then((said) => { if (current) setCan(said); }).catch(() => {});
        return () => { current = false; };
    }, []);

    const iconMissing = Boolean(can.can_make_icon && !can.has_icon);

    const restart = useCallback(async () => {
        setBusy('restart');
        try {
            const { uptime } = await api.status();
            await api.restart();
            // the page she serves may be a new one too
            if (await comeBack(uptime)) window.location.reload();
            else toast.error('She did not come back', 'Open her from her icon.');
        } catch (e) {
            toast.error('She could not restart', e.message);
        } finally {
            setBusy('');
        }
    }, [toast]);

    const turnOff = useCallback(async () => {
        const ok = await dialog.confirm({
            title: 'Turn her off?',
            message: iconMissing
                ? 'What she remembers is saved. To wake her again, start her as you did this time.'
                : 'What she remembers is saved. To wake her again, open her from her icon.',
            confirmLabel: 'Turn off',
        });
        if (!ok) return;
        setBusy('off');
        try {
            await api.turnOff();
        } catch (e) {
            toast.error('She is still on', e.message);
        } finally {
            setBusy('');
        }
    }, [dialog, toast, iconMissing]);

    return { canRestart: can.can_restart, canTurnOff: can.can_stop, iconMissing, busy, restart, turnOff };
}
