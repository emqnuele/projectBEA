import React from 'react';
import { usePower } from '../../state/power';
import { Glass } from '../glass/Glass';
import { Button } from '../ui/controls';

/** Off, and off and on again. */
export function PowerPanel() {
    const { canRestart, canTurnOff, busy, restart, turnOff } = usePower();
    if (!canRestart && !canTurnOff) return null;
    return (
        <Glass quiet className="flex flex-wrap items-center gap-3 rounded-b3 p-4">
            <div className="min-w-0 flex-1">
                <h2 className="font-display text-[13px] font-semibold text-text">On and off</h2>
                <p className="mt-1 text-[12px] leading-snug text-dim">
                    {busy === 'restart' ? 'She is coming back. This page reloads by itself.' : 'What she remembers is kept either way.'}
                </p>
            </div>
            <div className="flex shrink-0 gap-2">
                {canRestart && <Button size="sm" variant="outline" loading={busy === 'restart'} disabled={Boolean(busy)} onClick={restart}>Restart</Button>}
                {canTurnOff && <Button size="sm" variant="outline" loading={busy === 'off'} disabled={Boolean(busy)} onClick={turnOff}>Turn off</Button>}
            </div>
        </Glass>
    );
}
