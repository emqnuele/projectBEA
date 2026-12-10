import React from 'react';
import { cn } from '../../lib/cn';
import { clockTime } from '../../lib/format';

/** What she did, in order. `live` marks the last one as still going. */
export function DreamSteps({ steps, live = false, className }) {
    return (
        <ol className={cn('space-y-2', className)} aria-live={live ? 'polite' : undefined}>
            {steps.map((step, i) => {
                const now = live && i === steps.length - 1;
                return (
                    <li key={step.id} className={cn('flex items-start gap-3 text-[12px] leading-relaxed', live && 'rise')}>
                        <time className="tnum shrink-0 pt-px font-mono text-[11px] text-faint">{clockTime(step.at)}</time>
                        <span
                            aria-hidden="true"
                            className={cn('mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full', now && 'animate-[bea-pulse_1.8s_ease-in-out_infinite]')}
                            style={{ background: now ? 'var(--flux-think)' : step.kind === 'unusable' ? 'var(--flux-err)' : 'var(--flux-mute)' }}
                        />
                        <span className={cn('min-w-0 break-words', now ? 'text-text' : 'text-dim')}>{step.line}</span>
                    </li>
                );
            })}
        </ol>
    );
}
