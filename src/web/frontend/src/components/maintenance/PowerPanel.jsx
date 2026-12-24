import React, { useState } from 'react';
import { api } from '../../api';
import { usePower } from '../../state/power';
import { useToast } from '../../state/ToastProvider';
import { Glass } from '../glass/Glass';
import { Button } from '../ui/controls';

/** Off, and off and on again. */
export function PowerPanel() {
    const { canRestart, canTurnOff, iconMissing, busy, restart, turnOff } = usePower();
    const toast = useToast();
    const [icon, setIcon] = useState('');

    const makeIcon = async () => {
        setIcon('making');
        try {
            await api.makeIcon();
            setIcon('made');
            toast.success('Her icon is there', 'On your desktop, or among your programs. Click it to open her.');
        } catch (e) {
            setIcon('');
            toast.error('No icon was made', e.message);
        }
    };

    if (!canRestart && !canTurnOff) return null;
    return (
        <Glass quiet className="flex flex-wrap items-center gap-3 rounded-b3 p-4">
            <div className="min-w-0 flex-1">
                <h2 className="font-display text-[13px] font-semibold text-text">On and off</h2>
                <p className="mt-1 text-[12px] leading-snug text-dim">
                    {busy === 'restart' ? 'She is coming back. This page reloads by itself.' : 'What she remembers is kept either way.'}
                </p>
            </div>
            <div className="flex shrink-0 flex-wrap gap-2">
                {iconMissing && icon !== 'made' && <Button size="sm" variant="outline" loading={icon === 'making'} onClick={makeIcon}>Put her icon on this computer</Button>}
                {canRestart && <Button size="sm" variant="outline" loading={busy === 'restart'} disabled={Boolean(busy)} onClick={restart}>Restart</Button>}
                {canTurnOff && <Button size="sm" variant="outline" loading={busy === 'off'} disabled={Boolean(busy)} onClick={turnOff}>Turn off</Button>}
            </div>
        </Glass>
    );
}
