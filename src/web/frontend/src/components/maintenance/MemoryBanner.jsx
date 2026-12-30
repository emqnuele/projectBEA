import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AnimatePresence, motion } from 'framer-motion';
import { AlertTriangle, BrainCircuit, X } from 'lucide-react';
import { SETTLE } from '../../lib/springs';
import { changeText, isGoing } from '../../lib/memoryModel';
import { useBrain } from '../../state/BrainProvider';
import { useToast } from '../../state/ToastProvider';
import { IconButton } from '../ui/controls';
import { t } from '../../i18n/index.js';

/** Her memory going from one model to another, on every page for as long as it takes. */
export function MemoryBanner() {
    const { status, isMovingMemory, name } = useBrain();
    const toast = useToast();
    const change = status?.memory_change;
    const going = isGoing(change);
    const failed = change?.state === 'failed';
    const seen = useRef(false);
    const [putAway, setPutAway] = useState(false);

    useEffect(() => {
        if (going) { seen.current = true; setPutAway(false); return; }
        // with no answer from the engine nothing is known to be over
        if (!status || !seen.current) return;
        seen.current = false;
        if (!failed) toast.success(t('settingsMemoryModel.done'), t('settingsMemoryModel.doneNote'));
    }, [going, failed, status, toast]);

    const shown = going || (failed && !putAway);
    const tone = failed ? 'var(--flux-err)' : 'var(--flux-think)';
    return (
        <AnimatePresence>
            {shown && (
                <motion.div
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: 'auto' }}
                    exit={{ opacity: 0, height: 0 }}
                    role={failed ? 'alert' : 'status'}
                    className="overflow-hidden rounded-b2 border text-[13px]"
                    style={{
                        borderColor: `color-mix(in srgb, ${tone} 34%, transparent)`,
                        background: `color-mix(in srgb, ${tone} 10%, transparent)`,
                    }}
                >
                    <div className="flex items-center gap-2.5 px-3.5 py-2.5">
                        {failed
                            ? <AlertTriangle size={15} className="shrink-0" style={{ color: tone }} />
                            : <BrainCircuit size={15} className="shrink-0" style={{ color: tone }} />}
                        <p className="min-w-0 flex-1 leading-snug text-text">
                            {failed ? t('memoryBanner.failed') : changeText(change)}
                            {!failed && (
                                <span className="text-dim"> {isMovingMemory ? t('memoryBanner.standsStill', { name }) : t('memoryBanner.goesOn', { name })}</span>
                            )}
                        </p>
                        {going && change.state !== 'waiting' && change.state !== 'loading' && (
                            <span className="tnum shrink-0 font-mono text-[12px] text-dim">{change.percent}%</span>
                        )}
                        <Link to="/dashboard/settings/memory" className="shrink-0 text-[12px] font-medium text-dim underline underline-offset-2 hover:text-text">
                            {t('memoryBanner.details')}
                        </Link>
                        {failed && <IconButton size="sm" label={t('common.close')} onClick={() => setPutAway(true)}><X size={13} /></IconButton>}
                    </div>
                    {going && (
                        <motion.div className="h-0.5" style={{ background: tone }} initial={false} animate={{ width: `${change.percent}%` }} transition={SETTLE} />
                    )}
                </motion.div>
            )}
        </AnimatePresence>
    );
}
