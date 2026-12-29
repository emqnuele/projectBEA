import { useCallback, useEffect, useState } from 'react';
import { api, last } from '../api';
import { useDialog } from './DialogProvider';
import { useToast } from './ToastProvider';
import { t } from '../i18n/index.js';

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
    const [can, setCan] = useState(() => last(() => api.system()) ?? { can_restart: false, can_stop: false });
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
            else toast.error(t('power.sheDidNotComeBack'), t('power.openHerFromHerIcon'));
        } catch (e) {
            toast.error(t('power.sheCouldNotRestart'), e.message);
        } finally {
            setBusy('');
        }
    }, [toast]);

    const turnOff = useCallback(async () => {
        const ok = await dialog.confirm({
            title: t('power.turnHerOff'),
            message: iconMissing
                ? t('power.whatSheRemembersIsSaved')
                : t('power.whatSheRemembersIsSaved2'),
            confirmLabel: t('power.turnOff'),
        });
        if (!ok) return;
        setBusy('off');
        try {
            await api.turnOff();
        } catch (e) {
            toast.error(t('power.sheIsStillOn'), e.message);
        } finally {
            setBusy('');
        }
    }, [dialog, toast, iconMissing]);

    return { canRestart: can.can_restart, canTurnOff: can.can_stop, iconMissing, busy, restart, turnOff };
}
