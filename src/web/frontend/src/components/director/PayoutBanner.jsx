import React, { useEffect, useState } from 'react';
import { Coins } from 'lucide-react';
import { api } from '../../api';
import { stakes } from '../../lib/director';
import { useBrain } from '../../state/BrainProvider';
import { useToast } from '../../state/ToastProvider';
import { Glass } from '../glass/Glass';
import { Button } from '../ui/controls';

/** A prediction she has named the winner of. On every page: the viewers are waiting for it. */
export function PayoutBanner() {
    const { overview, events, refreshOverview } = useBrain();
    const toast = useToast();
    const [busy, setBusy] = useState('');
    const payout = overview?.payout;

    // the overview is only read every few seconds, and she has just said something about it
    const latest = events.find((e) => e.source === 'director')?.id;
    useEffect(() => { if (latest) refreshOverview(); }, [latest, refreshOverview]);

    if (!payout) return null;

    const answer = async (how, call, done) => {
        setBusy(how);
        try {
            await call({ prediction_id: payout.prediction_id, outcome_id: payout.outcome_id });
            toast.success(...done);
        } catch (e) {
            toast.error(how === 'confirm' ? 'Not confirmed' : 'Not refused', e.message);
        }
        await refreshOverview();
        setBusy('');
    };
    const ready = payout.active && payout.points != null;

    return (
        <Glass quiet role="region" aria-label="A payout to confirm" className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-3 rounded-b3 p-4">
            <Coins size={20} className="shrink-0" style={{ color: 'var(--flux-in)' }} />
            <div className="min-w-0 flex-1 basis-64">
                <h2 className="break-words font-display text-[15px] font-semibold text-text">{payout.question}</h2>
                <p className="mt-0.5 break-words text-[13px] text-dim">
                    She says <strong className="text-text">{payout.outcome}</strong> won. {stakes(payout)}
                </p>
                <p className="mt-1 max-w-[80ch] text-[11px] leading-snug text-faint">
                    {!payout.active && 'The director is off: turn it on to confirm, or settle this on Twitch. '}
                    A payout cannot be undone. Until you answer the points stay held and no other prediction
                    can start. If no winner is chosen within 24 hours, Twitch gives everybody their points back.
                </p>
            </div>
            <div className="flex shrink-0 items-center gap-2">
                <Button
                    variant="ghost" size="sm" disabled={Boolean(busy)} loading={busy === 'refuse'}
                    onClick={() => answer('refuse', api.refusePayout,
                        ['Refused', 'Nobody was paid. The points are still held on Twitch.'])}
                >
                    Refuse
                </Button>
                <Button
                    variant="primary" size="sm" disabled={!ready || Boolean(busy)} loading={busy === 'confirm'}
                    onClick={() => answer('confirm', api.confirmPayout,
                        ['Paid out', `The points went to "${payout.outcome}".`])}
                >
                    Confirm and pay
                </Button>
            </div>
        </Glass>
    );
}
