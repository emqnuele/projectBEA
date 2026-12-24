import { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import { useBrain } from '../state/BrainProvider';
import { useDialog } from '../state/DialogProvider';
import { useToast } from '../state/ToastProvider';

const LOOK_EVERY = 1500;

/**
 * Whether she can hear at all, and the one download that lets her.
 *
 * Asked for the first time somebody reaches for the microphone, not before: who
 * only writes should never pay for it.
 */
export function useEars(name) {
    const { status, refreshStatus } = useBrain();
    const dialog = useDialog();
    const toast = useToast();
    const [preparing, setPreparing] = useState(false);
    const deaf = status?.can_hear === false;

    useEffect(() => {
        if (!preparing) return undefined;
        const timer = setInterval(async () => {
            const ears = await api.canHear().catch(() => null);
            if (!ears || ears.loading) return;
            setPreparing(false);
            if (ears.ready && !ears.error) toast.success(`${name} can hear you now`, 'Hold the microphone button and talk.');
            else toast.error(`${name} still cannot hear you`, ears.error || 'The download did not finish. Try again.');
        }, LOOK_EVERY);
        return () => clearInterval(timer);
    }, [preparing, name, toast]);

    /** Runs `act` when she can hear, or offers what is missing instead. */
    const hearing = useCallback(async (act) => {
        if (preparing) return;
        if (!deaf) { act(); return; }
        try {
            const { megabytes } = await api.canHear();
            const ok = await dialog.confirm({
                title: `Let ${name} hear you?`,
                message: `To turn your voice into words, ${name} needs one download of about ${megabytes} MB. It happens once, and nothing you say leaves this computer. You can go on writing meanwhile.`,
                confirmLabel: 'Download it',
            });
            if (!ok) return;
            await api.giveEars();
            setPreparing(true);
            await refreshStatus();
        } catch (e) {
            toast.error(`${name} cannot hear you yet`, e.message);
        }
    }, [deaf, preparing, dialog, toast, name, refreshStatus]);

    return { hearing, preparing, deaf };
}
