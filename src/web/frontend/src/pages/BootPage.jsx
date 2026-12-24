import React, { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api';
import { Glass } from '../components/glass/Glass';
import { Button } from '../components/ui/controls';
import { Spinner } from '../components/ui/feedback';
import { HowToStart } from '../components/HowToStart';
import { t } from '../i18n/index.js';

const KNOCK_EVERY = 3000;

/**
 * The way in: to her, or to the one question she cannot start without.
 *
 * It used to list what was working and wait to be clicked. Everything it said
 * is on the screens behind it, so now it is only seen when she is not there.
 */
export default function BootPage() {
    const navigate = useNavigate();
    const [down, setDown] = useState(false);
    const [probing, setProbing] = useState(true);

    const probe = useCallback(async () => {
        setProbing(true);
        try {
            const { needed } = await api.welcome();
            navigate(needed ? '/welcome' : '/dashboard/companion', { replace: true });
        } catch {
            setDown(true);
        } finally {
            setProbing(false);
        }
    }, [navigate]);

    useEffect(() => { probe(); }, [probe]);

    useEffect(() => {
        if (!down) return undefined;
        const timer = setInterval(probe, KNOCK_EVERY);
        return () => clearInterval(timer);
    }, [down, probe]);

    if (!down) return <div className="grid h-full place-items-center"><Spinner size={22} /></div>;

    return (
        <main className="grid h-full place-items-center overflow-y-auto p-5">
            <Glass className="w-full max-w-md rounded-b4 p-8 text-center">
                <img src="/bea.png" alt="" width="96" height="96" className="mx-auto rounded-b3" />
                <h1 className="mt-5 font-display text-[26px] font-extrabold leading-tight tracking-tight text-text">{t('boot.beaIsOff')}</h1>
                <p className="mt-3 text-[14px] leading-relaxed text-dim"><HowToStart /></p>
                <div className="mt-5 flex justify-center gap-2">
                    <Button variant="outline" onClick={probe} loading={probing}>{t('boot.lookAgain')}</Button>
                    <Button variant="ghost" onClick={() => navigate('/dashboard')}>{t('boot.goInAnyway')}</Button>
                </div>
            </Glass>
        </main>
    );
}
