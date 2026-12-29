import React, { useState } from 'react';
import { api } from '../../api';
import { usePower } from '../../state/power';
import { useToast } from '../../state/ToastProvider';
import { Glass } from '../glass/Glass';
import { Button } from '../ui/controls';
import { t } from '../../i18n/index.js';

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
            toast.success(t('powerPanel.herIconIsThere'), t('powerPanel.onYourDesktopOrAmong'));
        } catch (e) {
            setIcon('');
            toast.error(t('powerPanel.noIconWasMade'), e.message);
        }
    };

    if (!canRestart && !canTurnOff) return null;
    return (
        <Glass quiet className="flex flex-wrap items-center gap-3 rounded-b3 p-4">
            <div className="min-w-0 flex-[1_1_16rem]">
                <h2 className="font-display text-[13px] font-semibold text-text">{t('powerPanel.onAndOff')}</h2>
                <p className="mt-1 text-[12px] leading-snug text-dim">
                    {busy === 'restart' ? t('powerPanel.sheIsComingBackThis') : t('powerPanel.whatSheRemembersIsKept')}
                </p>
            </div>
            <div className="flex flex-wrap gap-2">
                {iconMissing && icon !== 'made' && <Button size="sm" variant="outline" loading={icon === 'making'} onClick={makeIcon}>{t('powerPanel.putHerIconOnThis')}</Button>}
                {canRestart && <Button size="sm" variant="outline" loading={busy === 'restart'} disabled={Boolean(busy)} onClick={restart}>{t('powerPanel.restart')}</Button>}
                {canTurnOff && <Button size="sm" variant="outline" loading={busy === 'off'} disabled={Boolean(busy)} onClick={turnOff}>{t('powerPanel.turnOff')}</Button>}
            </div>
        </Glass>
    );
}
