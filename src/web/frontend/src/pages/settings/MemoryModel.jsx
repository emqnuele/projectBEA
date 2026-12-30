import React, { useCallback, useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import { AlertTriangle, Download, Sparkles } from 'lucide-react';
import { api, last } from '../../api';
import { changeText, isGoing } from '../../lib/memoryModel';
import { SETTLE } from '../../lib/springs';
import { Button } from '../../components/ui/controls';
import { Skeleton } from '../../components/ui/feedback';
import { OptionCard } from '../../components/ui/OptionCard';
import { useBrain } from '../../state/BrainProvider';
import { useToast } from '../../state/ToastProvider';
import { locale, t } from '../../i18n/index.js';

const SMALL = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2';
const BIG = 'google/embeddinggemma-300m';

// how often each found the right memory in tools/recall_bench.py, out of a hundred
const TOLD = {
    [SMALL]: { score: 87, get name() { return t('settingsMemoryModel.balanced'); }, get note() { return t('settingsMemoryModel.balancedNote'); } },
    [BIG]: { score: 96, get name() { return t('settingsMemoryModel.best'); }, get note() { return t('settingsMemoryModel.bestNote'); } },
};

const room = (mb) => (mb >= 1000 ? `${(mb / 1000).toLocaleString(locale(), { maximumFractionDigits: 1 })} GB` : `${mb} MB`);

/**
 * How well she remembers, as one choice of two.
 *
 * It is not part of the form around it: the new model is fetched while she goes on
 * with the old one, then she stands still until it has read all she has.
 */
export function MemoryModel() {
    const [state, setState] = useState(() => last(() => api.memoryModel()) ?? null);
    const [picked, setPicked] = useState('');
    const [asking, setAsking] = useState(false);
    const toast = useToast();
    const running = Boolean(state && isGoing(state.job));

    const refresh = useCallback(() => api.memoryModel().then(setState).catch(() => { }), []);
    // one that starts by itself, when she does, is seen from here too
    const { status, refreshStatus } = useBrain();
    const elsewhere = status?.memory_change?.state;
    useEffect(() => { refresh(); }, [refresh, elsewhere]);
    useEffect(() => {
        if (!running) return undefined;
        const timer = setInterval(refresh, 700);
        return () => clearInterval(timer);
    }, [running, refresh]);

    // what was picked has been carried out, and is the one she is on
    useEffect(() => { if (state?.job.state === 'done') setPicked(''); }, [state?.job.state]);

    if (!state) return <Skeleton className="h-32" />;

    const { models, job, available, stale, memories } = state;
    const current = models.find((m) => m.current);
    const chosen = running ? job.model : picked || current?.id;
    const next = models.find((m) => m.id === chosen && (!m.current || stale));

    const start = async () => {
        setAsking(true);
        try {
            setState(await api.changeMemoryModel(next.id));
            refreshStatus();
        } catch (e) {
            toast.error(t('settingsMemoryModel.couldNotStart'), e.message);
        } finally {
            setAsking(false);
        }
    };

    return (
        <section className="@container space-y-2.5" aria-labelledby="memory-model">
            <div>
                <h3 id="memory-model" className="text-[13px] font-semibold text-text">{t('settingsMemoryModel.title')}</h3>
                <p className="mt-0.5 text-[12px] leading-snug text-faint">{t('settingsMemoryModel.hint')}</p>
            </div>
            <div className="grid gap-2.5 @md:grid-cols-2">
                {models.map((model) => {
                    const told = TOLD[model.id];
                    return (
                        <OptionCard
                            key={model.id}
                            name={told?.name ?? t('settingsMemoryModel.yours')}
                            tag={model.size_mb ? room(model.size_mb) : undefined}
                            note={told?.note ?? model.id}
                            foot={told && <Score value={told.score} />}
                            chosen={model.id === chosen}
                            aria-pressed={model.id === chosen}
                            title={model.id}
                            disabled={running || !available}
                            onChoose={() => setPicked(model.id)}
                        />
                    );
                })}
            </div>

            {!available && <p className="text-[12px] leading-snug text-faint">{t('settingsMemoryModel.memoryIsOff')}</p>}

            {running && (
                <div className="rounded-b2 border border-line bg-fill p-3.5" role="status">
                    <p className="flex items-baseline justify-between gap-3 text-[13px] text-text">
                        {changeText(job)}
                        <span className="tnum font-mono text-[12px] text-dim">{job.percent}%</span>
                    </p>
                    <Bar value={job.percent} className="mt-2 h-1.5" />
                    <p className="mt-2 text-[12px] leading-snug text-faint">{job.state === 'reading' ? t('settingsMemoryModel.standsStill') : t('settingsMemoryModel.meanwhile')}</p>
                </div>
            )}

            {!running && available && next && (
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-b2 border border-line bg-fill p-3.5">
                    <p className="min-w-0 flex-1 basis-56 text-[12px] leading-snug text-dim">
                        {stale && next.current ? t('settingsMemoryModel.stale')
                            : next.here ? t('settingsMemoryModel.alreadyHere') : t('settingsMemoryModel.willDownload', { size: room(next.size_mb) })}
                        {' '}{t('settingsMemoryModel.willStandStill', { memories: memories.toLocaleString(locale()) })}
                    </p>
                    <Button size="sm" variant="primary" onClick={start} loading={asking}>
                        {next.here ? <Sparkles size={13} /> : <Download size={13} />}
                        {next.current ? t('settingsMemoryModel.readAgain') : next.here ? t('common.use') : t('settingsMemoryModel.downloadAndUse')}
                    </Button>
                </div>
            )}

            {job.state === 'failed' && (
                <p className="flex items-start gap-1.5 text-[12px] leading-snug" style={{ color: 'var(--flux-err)' }} role="alert">
                    <AlertTriangle size={12} className="mt-0.5 shrink-0" />
                    <span>{t('settingsMemoryModel.failed')} {job.error}</span>
                </p>
            )}
        </section>
    );
}

function Score({ value }) {
    return (
        <>
            <span className="mb-1.5 block">{t('settingsMemoryModel.found', { value })}</span>
            <Bar value={value} className="h-1" />
        </>
    );
}

function Bar({ value, className }) {
    return (
        <span className={`block overflow-hidden rounded-full bg-fill-3 ${className}`}>
            <motion.span
                className="block h-full rounded-full" style={{ background: 'var(--vital)' }}
                initial={false} animate={{ width: `${value}%` }} transition={SETTLE}
            />
        </span>
    );
}
