import React from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { AnimatePresence, motion } from 'framer-motion';
import { ArrowDownToLine, RotateCw, X } from 'lucide-react';
import { useUpdate } from '../../state/UpdateProvider';
import { SETTLE } from '../../lib/springs';
import { updateId, updateLabel } from '../../lib/update';
import { t } from '../../i18n/index.js';

/**
 * The one piece of update chrome that follows you around.
 *
 * It has two things to say and they are not the same thing: there is a new
 * version, or there is a new version already on disk and she is still running
 * the old one. The second matters more — somebody has already clicked, and
 * without this they would sit looking at the old dashboard wondering whether
 * the update did anything.
 */
export function UpdatePill() {
    const { available, running, restartRequired, status, dismiss } = useUpdate();
    const navigate = useNavigate();
    const { pathname } = useLocation();

    const mode = restartRequired ? 'restart' : running ? 'running' : available ? 'available' : null;
    // it only leads to the maintenance screen, which says all of this in full
    if (!mode || pathname.startsWith('/dashboard/maintenance')) return null;

    const copy = {
        available: { icon: ArrowDownToLine, label: updateLabel(status), colour: 'var(--vital)' },
        running: { icon: ArrowDownToLine, label: t('updatePill.updating'), colour: 'var(--flux-think)' },
        restart: { icon: RotateCw, label: t('updatePill.restartToFinish'), colour: 'var(--vital)' },
    }[mode];
    const Icon = copy.icon;

    return (
        <AnimatePresence>
            <motion.div
                initial={{ opacity: 0, scale: 0.94 }}
                animate={{ opacity: 1, scale: 1 }}
                exit={{ opacity: 0, scale: 0.94 }}
                transition={SETTLE}
                className="flex items-center"
            >
                <button
                    onClick={() => navigate('/dashboard/maintenance')}
                    title={`${copy.label}: ${t('updatePill.openMaintenance')}`}
                    aria-label={`${copy.label}: ${t('updatePill.openMaintenance')}`}
                    className="inline-flex h-8 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 text-[12px] font-semibold transition-all hover:brightness-110"
                    style={{
                        color: copy.colour,
                        borderColor: `color-mix(in srgb, ${copy.colour} 34%, transparent)`,
                        background: `color-mix(in srgb, ${copy.colour} 12%, transparent)`,
                    }}
                >
                    <motion.span
                        animate={mode === 'running' ? { y: [0, 2, 0] } : {}}
                        transition={{ repeat: Infinity, duration: 1.4, ease: 'easeInOut' }}
                        className="grid place-items-center"
                    >
                        <Icon size={12} strokeWidth={2.6} />
                    </motion.span>
                    <span className="hidden @min-[44rem]/bar:inline">{copy.label}</span>
                </button>

                {mode === 'available' && (
                    <button
                        onClick={() => dismiss(updateId(status))}
                        aria-label={t('common.notNow')}
                        title={t('common.notNow')}
                        className="grid h-8 w-6 place-items-center @max-md/bar:hidden pointer-coarse:w-8 rounded-full text-faint transition-colors hover:text-text"
                    >
                        <X size={11} />
                    </button>
                )}
            </motion.div>
        </AnimatePresence>
    );
}
