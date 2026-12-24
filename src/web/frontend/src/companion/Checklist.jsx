import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { Check, CircleDashed, TriangleAlert } from 'lucide-react';
import { api } from '../api';
import { cn } from '../lib/cn';
import { Button } from '../components/ui/controls';
import { Spinner } from '../components/ui/feedback';
import { readiness } from './readiness';
import { t } from '../i18n/index.js';

const TESTS = { mind: api.testLlm, voice: api.testTts };

const MARK = {
    get ready() { return <Check size={15} style={{ color: 'var(--vital)' }} aria-label={t('checklist.ready')} />; },
    get broken() { return <TriangleAlert size={15} style={{ color: 'var(--flux-err)' }} aria-label={t('checklist.notReady')} />; },
    get unknown() { return <CircleDashed size={15} className="text-faint" aria-label={t('checklist.notChecked')} />; },
    checking: <Spinner size={14} />,
};

export default function Checklist({ name, items, blocked, companionBody, voiceOff, className }) {
    const [results, setResults] = useState({});
    const [busy, setBusy] = useState({});

    const run = async (id) => {
        setBusy((b) => ({ ...b, [id]: true }));
        try {
            const result = await TESTS[id]();
            setResults((r) => ({ ...r, [id]: result }));
        } catch (e) {
            setResults((r) => ({ ...r, [id]: { ok: false, message: e.message } }));
        } finally {
            setBusy((b) => ({ ...b, [id]: false }));
        }
    };

    return (
        <section aria-label={t('checklist.whatNeeds', { name })} className={cn('min-h-0 border-line py-3', className)}>
            <h3 className="text-[12px] font-semibold">{t('checklist.isEverythingWorking')}</h3>
            <ul className="mt-2 flex flex-col">
                {readiness({ results, busy, items, blocked, companionBody, voiceOff }).map((row) => (
                    <li key={row.id} className="flex items-start gap-2.5 border-t border-line py-2 first:border-t-0">
                        <span className="mt-0.5 shrink-0">{MARK[row.state]}</span>
                        <div className="min-w-0 flex-1">
                            <p className="text-[12.5px]">{row.label}</p>
                            {row.note && <p className="break-words text-[11px] text-faint">{row.note}</p>}
                        </div>
                        {row.test && (
                            <Button size="sm" variant="outline" disabled={busy[row.id]} onClick={() => run(row.id)}>
                                {row.test}
                            </Button>
                        )}
                        <Link to={`/dashboard/settings/${row.settings}`} className="shrink-0 py-1.5 text-[11px] text-dim underline underline-offset-2 hover:text-text">
                            {t('common.settings')}
                        </Link>
                    </li>
                ))}
            </ul>
        </section>
    );
}
