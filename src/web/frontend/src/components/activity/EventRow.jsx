import React, { useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { cn, fluxOf } from '../../lib/cn';
import { clockTime } from '../../lib/format';
import { eventLine } from '../../lib/modelError';
import { t } from '../../i18n/index.js';

/** One line of the raw log, with everything the engine sent along behind a click. */
export function EventRow({ event }) {
    const [open, setOpen] = useState(false);
    const flux = fluxOf(event);
    const line = eventLine(event);
    const metadata = Object.entries(
        line === event.message ? event.metadata || {} : { ...event.metadata, [t('activity.providerSaid')]: event.message },
    );

    return (
        // css, not a layout animation: hundreds of rows re-measured on every new line stutters
        <div className="rise border-b border-line last:border-0">
            <button
                onClick={() => metadata.length && setOpen((v) => !v)}
                className={cn(
                    'flex w-full items-start gap-3 px-3 py-2 text-left transition-colors hover:bg-fill',
                    !metadata.length && 'cursor-default',
                )}
            >
                <span className="tnum shrink-0 pt-px font-mono text-[11px] text-faint">
                    {clockTime(event.timestamp)}
                </span>
                <span
                    className="w-[4.5rem] shrink-0 rounded px-1.5 py-0.5 text-center font-mono text-[11px] font-bold"
                    style={{ color: flux.color, background: `color-mix(in srgb, ${flux.color} 13%, transparent)` }}
                >
                    {flux.label}
                </span>
                <span className="min-w-0 flex-1 break-words font-mono text-[12px] leading-relaxed text-dim">
                    {line}
                </span>
                {metadata.length > 0 && (
                    <span className="shrink-0 font-mono text-[11px] text-faint">{t('activity.fields', { count: metadata.length })}</span>
                )}
            </button>

            <AnimatePresence>
                {open && (
                    <motion.dl
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: 'auto', opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        className="overflow-hidden bg-sunk px-3 pb-2.5 pl-[9rem]"
                    >
                        {metadata.map(([key, value]) => (
                            <div key={key} className="flex gap-3 border-b border-line py-1 last:border-0">
                                <dt className="w-28 shrink-0 font-mono text-[11px] text-faint">{key}</dt>
                                <dd className="min-w-0 flex-1 whitespace-pre-wrap break-words font-mono text-[10.5px] text-dim">
                                    {typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value)}
                                </dd>
                            </div>
                        ))}
                    </motion.dl>
                )}
            </AnimatePresence>
        </div>
    );
}
