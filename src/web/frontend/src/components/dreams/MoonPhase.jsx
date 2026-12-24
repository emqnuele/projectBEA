import React from 'react';
import { cn } from '../../lib/cn';
import { fullness, kept } from '../../lib/dreams';
import { t } from '../../i18n/index.js';

const R = 9;

/** A dream's moon: dark when she kept nothing, full when she kept a lot. */
export function MoonPhase({ dream, size = 22, className }) {
    const running = dream.status === 'running';
    const broken = dream.status === 'failed';
    const lit = running ? 0.5 : fullness(dream);
    const n = kept(dream);
    const label = running ? t('common.dreaming') : broken ? t('moonPhase.failed') : t('moonPhase.thingsKept', { count: n });
    return (
        <svg
            viewBox="-12 -12 24 24"
            width={size}
            height={size}
            role="img"
            aria-label={label}
            className={cn('shrink-0', running && 'icon-breathe', className)}
        >
            <title>{label}</title>
            <circle
                r={R}
                fill="var(--fill-2)"
                stroke={broken ? 'var(--flux-err)' : 'var(--line-strong)'}
                strokeDasharray={broken ? '3 2.5' : undefined}
            />
            {lit > 0 && !broken && (
                <path
                    d={`M0 ${-R} A${R} ${R} 0 0 1 0 ${R} A${R * Math.abs(1 - 2 * lit)} ${R} 0 0 ${lit > 0.5 ? 1 : 0} 0 ${-R}`}
                    fill="var(--flux-think)"
                />
            )}
        </svg>
    );
}
