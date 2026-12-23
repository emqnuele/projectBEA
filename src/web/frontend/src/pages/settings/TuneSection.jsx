import React, { useCallback, useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import { AudioLines, Check, Download, Ear, Gauge, Loader2 } from 'lucide-react';
import { api } from '../../api';
import { cn } from '../../lib/cn';
import { barOf, verdictOf } from '../../lib/voice';
import { SETTLE } from '../../lib/springs';
import { Button } from '../../components/ui/controls';
import { Select } from '../../components/ui/fields';
import { useToast } from '../../state/ToastProvider';
import { Group } from './parts';
import { useVoiceCatalogue } from './useVoiceCatalogue';

const KINDS = [
    { id: 'voice', title: 'Her voice', icon: AudioLines, field: 'tts_provider', timed: 'to start talking' },
    { id: 'ears', title: 'Her ears', icon: Ear, field: 'stt_provider', timed: 'to hear a sentence' },
];
const keyOf = ({ kind, id }) => `${kind}:${id}`;

/**
 * Which engines this machine runs best, found by running them.
 *
 * Every number on the page was measured here a moment ago, which is what makes
 * the recommendation worth taking.
 */
export function TuneSection({ config, update }) {
    const toast = useToast();
    const [state, setState] = useState(null);
    const [skipped, setSkipped] = useState(null);
    const { languages } = useVoiceCatalogue();
    // hers, unless another is picked here
    const [language, setLanguage] = useState('');
    const running = Boolean(state?.running);

    const refresh = useCallback(() => api.tuning(language).then(setState).catch(() => { }), [language]);
    useEffect(() => { refresh(); }, [refresh]);
    useEffect(() => {
        if (!running) return undefined;
        const timer = setInterval(refresh, 700);
        return () => clearInterval(timer);
    }, [running, refresh]);

    if (!state) return null;
    // what is already on the disk is tried; a download is asked for, never sprung on somebody
    const out = skipped ?? new Set(state.candidates.filter((c) => !c.here).map(keyOf));
    const chosen = state.candidates.filter((c) => !out.has(keyOf(c)));
    const toDownload = chosen.filter((c) => !c.here).reduce((sum, c) => sum + c.megabytes, 0);

    const toggle = (candidate) => {
        const next = new Set(out);
        if (!next.delete(keyOf(candidate))) next.add(keyOf(candidate));
        setSkipped(next);
    };
    const start = async () => {
        try {
            const ids = (kind) => chosen.filter((c) => c.kind === kind).map((c) => c.id);
            await api.startTuning(ids('voice'), ids('ears'), language);
            // the answer to the start does not carry the candidates
            await refresh();
        } catch (e) {
            toast.error('It could not start', e.message);
        }
    };

    return (
        <>
            <Group
                title="Fit to this PC"
                description={`The engines that run here say a line and hear it back, one at a time, on this machine's ${state.cores} ${state.cores === 1 ? 'core' : 'cores'}. Try it with the game and the stream open: that is when it matters.`}
            >
                <div className="flex flex-wrap items-center gap-3">
                    {running ? (
                        <Button size="lg" onClick={() => api.stopTuning().then(refresh)}>
                            <Loader2 size={15} className="animate-spin" /> Stop after this one
                        </Button>
                    ) : (
                        <Button size="lg" variant="primary" onClick={start} disabled={!chosen.length}>
                            <Gauge size={16} /> {state.results.length ? 'Try them again' : 'Find the best for this PC'}
                        </Button>
                    )}
                    <div className="w-36">
                        <Select
                            aria-label="Language" value={language || state.tried_in} disabled={running}
                            onChange={(e) => { setLanguage(e.target.value); setSkipped(null); }}
                        >
                            {languages.filter((l) => l.code !== 'auto').map((l) => <option key={l.code} value={l.code}>in {l.label}</option>)}
                        </Select>
                    </div>
                    <p role="status" className="text-[11px] text-faint">
                        {running
                            ? `Trying ${state.now} · ${state.done + 1} of ${state.total}`
                            : state.error || (toDownload ? `Downloads ${toDownload} MB first.` : `${chosen.length} engines, already on this machine.`)}
                    </p>
                </div>
                {running && (
                    <div className="h-1 overflow-hidden rounded-full bg-fill-3">
                        <motion.div
                            className="h-full rounded-full bg-[color:var(--vital)]" transition={SETTLE}
                            initial={false} animate={{ width: `${((state.done + 0.5) / state.total) * 100}%` }}
                        />
                    </div>
                )}
            </Group>

            {!running && <Best state={state} config={config} update={update} />}

            {KINDS.map((kind) => (
                <KindResults
                    key={kind.id} kind={kind} state={state} out={out} onToggle={running ? null : toggle}
                    best={running ? null : state.picks[kind.id]?.id} inUse={config[kind.field]}
                />
            ))}
        </>
    );
}

/** The pair to use, and one click to put it on the page. */
function Best({ state, config, update }) {
    const found = KINDS.filter((kind) => state.picks[kind.id]);
    if (!found.length) return null;
    const labelOf = (kind, id) => state.candidates.find((c) => c.kind === kind && c.id === id)?.label || id;
    const already = found.every((kind) => config[kind.field] === state.picks[kind.id].id);
    const limited = config.language && config.language !== 'auto' ? [] : found
        .map((kind) => state.candidates.find((c) => c.kind === kind.id && c.id === state.picks[kind.id].id))
        .filter((c) => c?.languages.length);
    const tight = found.filter((kind) => !state.picks[kind.id].comfortable);
    return (
        <Group title="Best for this PC">
            <div className="flex flex-wrap items-end justify-between gap-4">
                <p className="font-display text-[22px] font-semibold leading-tight text-text">
                    {found.map((kind) => labelOf(kind.id, state.picks[kind.id].id)).join(' + ')}
                </p>
                {already
                    ? <span className="flex items-center gap-1.5 text-[12px] text-dim"><Check size={14} /> On this page already</span>
                    : (
                        <Button variant="primary" onClick={() => found.forEach((kind) => update(kind.field, state.picks[kind.id].id))}>
                            Use {found.length > 1 ? 'them' : 'it'}
                        </Button>
                    )}
            </div>
            {limited.map((c) => (
                <p key={c.kind} className="text-[12px] leading-snug text-dim">
                    She has no fixed language, and {c.label} {c.kind === 'voice' ? 'speaks' : 'understands'} only {c.languages.join(', ')}.
                </p>
            ))}
            {tight.length > 0 && (
                <p className="text-[12px] leading-snug text-dim">
                    {tight.map((kind) => kind.title).join(' and ')} would still be slow here. An online engine takes the work off this machine.
                </p>
            )}
        </Group>
    );
}

function KindResults({ kind, state, out, onToggle, best, inUse }) {
    const Icon = kind.icon;
    const rows = state.candidates.filter((c) => c.kind === kind.id)
        .map((candidate) => ({ candidate, result: state.results.find((r) => r.kind === kind.id && r.id === candidate.id) }))
        // fastest first, then the ones nobody tried
        .sort((a, b) => (a.result ? a.result.ms || Infinity : Infinity) - (b.result ? b.result.ms || Infinity : Infinity));
    if (!rows.length) {
        return (
            <Group title={kind.title}>
                <p className="text-[12px] text-faint">No engine that runs here speaks her language.</p>
            </Group>
        );
    }
    return (
        <Group
            title={<span className="flex items-center gap-1.5"><Icon size={14} /> {kind.title}</span>}
            description={`How long it takes ${kind.timed}. Shorter is better.`}
        >
            <ul className="space-y-3.5">
                {rows.map(({ candidate, result }) => (
                    <li key={candidate.id}>
                        <div className="flex items-center gap-2.5">
                            <label className="flex min-w-0 cursor-pointer items-center gap-2.5">
                                <input
                                    type="checkbox" checked={!out.has(keyOf(candidate))} disabled={!onToggle}
                                    onChange={() => onToggle(candidate)} className="h-4 w-4 shrink-0 accent-[color:var(--vital)]"
                                />
                                <span className={cn('truncate text-[13px] font-medium', result ? 'text-text' : 'text-dim')}>{candidate.label}</span>
                            </label>
                            {best === candidate.id && <Tag strong>best here</Tag>}
                            {inUse === candidate.id && <Tag>on the page</Tag>}
                            {!candidate.here && (
                                <span className="flex items-center gap-1 text-[10px] text-faint"><Download size={11} /> {candidate.megabytes} MB</span>
                            )}
                            {result && !result.error && (
                                <span className="ml-auto shrink-0 font-mono text-[12px] tabular-nums text-text">{result.ms} ms</span>
                            )}
                        </div>
                        {result && (
                            <div className="mt-1.5 pl-[1.625rem]">
                                {!result.error && (
                                    <div className="h-1.5 rounded-[4px] bg-fill-2" title={`${candidate.label}: ${result.ms} ms, ${verdictOf(result)}`}>
                                        <motion.div
                                            className="h-full rounded-[4px] bg-[color:var(--vital)]" transition={SETTLE}
                                            initial={{ width: 0 }} animate={{ width: `${barOf(result, state.results) * 100}%` }}
                                        />
                                    </div>
                                )}
                                <p className="mt-1 text-[11px] leading-snug text-faint" style={result.error ? { color: 'var(--flux-err)' } : undefined}>
                                    {verdictOf(result)}
                                    {result.heard && result.right < 0.995 && <>: “{result.heard}”</>}
                                </p>
                            </div>
                        )}
                    </li>
                ))}
            </ul>
        </Group>
    );
}

const Tag = ({ strong, children }) => (
    <span className={cn('shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-medium', strong ? 'border-transparent bg-text text-bg' : 'border-line text-faint')}>
        {children}
    </span>
);
