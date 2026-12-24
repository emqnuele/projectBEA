import React from 'react';
import { Glass } from '../components/glass/Glass';
import { Button } from '../components/ui/controls';
import { t } from '../i18n/index.js';
import { Rich } from '../i18n/Rich';

/** She has no password, and this browser did not come in from her icon. */
export default function TicketPage({ onRetry }) {
    return (
        <main className="grid h-full place-items-center overflow-y-auto p-5">
            <Glass className="w-full max-w-md rounded-b4 p-8 text-center">
                <img src="/bea.png" alt="" width="96" height="96" className="mx-auto rounded-b3" />
                <h1 className="mt-5 font-display text-[26px] font-extrabold leading-tight tracking-tight text-text">{t('ticket.openBeaFromHerIcon')}</h1>
                <p className="mt-3 text-[14px] leading-relaxed text-dim">
                    {t('ticket.sheIsOnThisBrowser')}
                </p>
                <p className="mt-3 text-[13px] leading-relaxed text-dim">
                    <Rich id="ticket.noIconInATerminal" tags={{ code: (text) => <code className="font-mono text-text">{text}</code> }} />
                </p>
                <Button variant="outline" className="mt-5" onClick={onRetry}>{t('ticket.lookAgain')}</Button>
            </Glass>
        </main>
    );
}
