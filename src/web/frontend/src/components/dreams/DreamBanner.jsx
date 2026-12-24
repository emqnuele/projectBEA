import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { relativeTime } from '../../lib/format';
import { isNews, lastRead, markRead, summaryOf } from '../../lib/dreams';
import { useLatestDream } from '../../hooks/useDreams';
import { Glass } from '../glass/Glass';
import { Button } from '../ui/controls';
import { MoonPhase } from './MoonPhase';
import { t } from '../../i18n/index.js';

/** The first thing on the overview after she has slept, until it is read or put away. */
export function DreamBanner() {
    const dream = useLatestDream();
    const [read, setRead] = useState(lastRead);

    if (!isNews(dream, read)) return null;

    const dismiss = () => {
        markRead(dream.id);
        setRead(dream.id);
    };

    return (
        <Glass quiet className="rise mb-2.5 flex flex-wrap items-center gap-x-4 gap-y-3 rounded-b3 p-4">
            <MoonPhase dream={dream} size={36} />
            <div className="min-w-0 flex-1 basis-64">
                <h2 className="font-display text-[15px] font-semibold text-text">
                    {t('dreamBanner.whileSheSlept', { ended_at: relativeTime(dream.ended_at) })}
                </h2>
                <p className="mt-0.5 max-w-[75ch] text-[13px] leading-snug text-dim">{summaryOf(dream)}</p>
            </div>
            <div className="flex shrink-0 items-center gap-2">
                <Button variant="ghost" size="sm" onClick={dismiss}>{t('dreamBanner.dismiss')}</Button>
                <Link
                    to={`/dashboard/dreams/${dream.id}`}
                    className="inline-flex h-8 items-center rounded-b1 bg-text px-3 text-xs font-semibold text-bg hover:opacity-90"
                >
                    {t('dreamBanner.readTheDream')}
                </Link>
            </div>
        </Glass>
    );
}
