import React, { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { Download, Loader2, Pause, Play, Undo2, X } from 'lucide-react';
import { cn } from '../../lib/cn';
import { castOf, paceOf, restored } from '../../lib/takes';
import { SETTLE } from '../../lib/springs';
import { IconButton } from '../../components/ui/controls';
import { TextArea } from '../../components/ui/fields';
import { Group } from './parts';
import { t } from '../../i18n/index.js';

// how she can be told to feel it. The engines that act get the word, the
// others get a pace and a pitch.
const MOODS = [
    { id: '', get label() { return t('settingsVoiceStudio.plain'); } }, { id: 'happy', get label() { return t('settingsVoiceStudio.happy'); } }, { id: 'surprised', get label() { return t('settingsVoiceStudio.surprised'); } },
    { id: 'sad', get label() { return t('settingsVoiceStudio.sad'); } }, { id: 'angry', get label() { return t('settingsVoiceStudio.angry'); } }, { id: 'bored', get label() { return t('settingsVoiceStudio.bored'); } },
];

/**
 * The line she is tried with, and the takes made of it.
 *
 * Everything on the page is what the next take is made of, saved or not, so a
 * voice is chosen by ear and only then given to her.
 */
export function VoiceStudio({ studio, line, config, providers, update }) {
    const text = studio.text ?? line;
    const { making, playing } = studio;
    const engine = providers.find((p) => p.id === config.tts_provider);
    const [latest, ...older] = studio.takes;
    const wear = (take) => restored(config, take.settings).forEach(([field, value]) => update(field, value));

    const [card, away] = useScrolledAway();

    return (
        <>
            <div ref={card}>
                <Group
                    title={t('settingsVoiceStudio.studio')}
                    description={t('settingsVoiceStudio.hearHerAsThisPage')}
                >
                    <TextArea
                        aria-label={t('settingsVoiceStudio.whatSheSays')} rows={2} maxLength={400} value={text} className="text-[15px] leading-relaxed"
                        onChange={(e) => studio.setText(e.target.value)}
                        onKeyDown={(e) => {
                            if (e.key !== 'Enter' || !(e.metaKey || e.ctrlKey)) return;
                            e.preventDefault();
                            if (text.trim()) studio.hear(text);
                        }}
                    />

                    <div className="flex items-center gap-4">
                        <BigPlay busy={making === 'line'} disabled={!text.trim()} onClick={() => studio.hear(text)} />
                        <div className="min-w-0 flex-1">
                            {latest
                                ? <Wave take={latest} playing={playing?.id === latest.id ? playing.audio : null} className="h-14" onSeek={() => studio.play(latest)} />
                                : <div className="h-14 rounded-b2 border border-dashed border-line" aria-hidden />}
                        </div>
                    </div>

                    <p role="status" className="text-[11px] leading-snug text-faint" style={studio.error ? { color: 'var(--flux-err)' } : undefined}>
                        {statusOf({ studio, engine, latest })}
                    </p>

                    <div role="group" aria-label={t('settingsVoiceStudio.howSheFeelsIt')} className="flex flex-wrap gap-1.5">
                        {MOODS.map(({ id, label }) => (
                            <button
                                key={id} type="button" aria-pressed={studio.mood === id} onClick={() => studio.setMood(id)}
                                className={cn(
                                    'rounded-full border px-3 py-1 text-[11px] font-medium transition-colors',
                                    studio.mood === id ? 'border-transparent bg-text text-bg' : 'border-line text-dim hover:border-line-strong hover:text-text',
                                )}
                            >
                                {label}
                            </button>
                        ))}
                    </div>

                    {studio.takes.length > 0 && (
                        <ol aria-label={t('settingsVoiceStudio.takes')} className="space-y-1.5">
                            <AnimatePresence initial={false}>
                                {[latest, ...older].map((take) => (
                                    <motion.li
                                        key={take.id} layout="position" transition={SETTLE}
                                        initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}
                                    >
                                        <Take
                                            take={take} cast={castOf(take.settings, providers)}
                                            audio={playing?.id === take.id ? playing.audio : null}
                                            worn={restored(config, take.settings).length === 0}
                                            onPlay={() => (playing?.id === take.id ? studio.stop() : studio.play(take))}
                                            onWear={() => wear(take)} onDrop={() => studio.drop(take)}
                                        />
                                    </motion.li>
                                ))}
                            </AnimatePresence>
                        </ol>
                    )}
                </Group>
            </div>
            <Remote studio={studio} text={text} latest={latest} shown={away} />
        </>
    );
}

/** Whether the element has gone up and out of view. */
function useScrolledAway() {
    const element = useRef(null);
    const [away, setAway] = useState(false);
    useEffect(() => {
        const watch = new IntersectionObserver(([entry]) => {
            setAway(!entry.isIntersecting && entry.boundingClientRect.top < 0);
        });
        watch.observe(element.current);
        return () => watch.disconnect();
    }, []);
    return [element, away];
}

/** The play button that follows down the page, to where the knobs are. */
function Remote({ studio, text, latest, shown }) {
    const { playing, making } = studio;
    return (
        // no height of its own: showing it must not push the knob somebody is holding
        <div className="sticky top-2 z-20 h-0">
            <AnimatePresence>
                {shown && (
                    <motion.div
                        initial={{ opacity: 0, y: -10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -10 }} transition={SETTLE}
                        className="mx-auto flex w-full max-w-md items-center gap-3 rounded-full border border-line-strong bg-[color:var(--glass-solid)] py-1.5 pl-1.5 pr-5 shadow-lg"
                    >
                        <button
                            type="button" aria-label={t('settingsVoiceStudio.hearItWithTheseSettings')} disabled={!text.trim() || Boolean(making)} onClick={() => studio.hear(text)}
                            className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-[color:var(--vital)] text-white transition-[transform,filter] duration-150 hover:brightness-110 active:scale-95"
                        >
                            {making ? <Loader2 size={15} className="animate-spin" /> : <Play size={14} className="ml-0.5 fill-current" />}
                        </button>
                        {latest && !studio.error
                            ? <Wave take={latest} playing={playing?.id === latest.id ? playing.audio : null} className="h-7 min-w-0 flex-1" onSeek={() => studio.play(latest)} />
                            : (
                                <span className="block min-w-0 flex-1 truncate text-[11px] text-faint" style={studio.error ? { color: 'var(--flux-err)' } : undefined}>
                                    {studio.error || text}
                                </span>
                            )}
                    </motion.div>
                )}
            </AnimatePresence>
        </div>
    );
}

function statusOf({ studio, engine, latest }) {
    if (studio.error) return studio.error;
    if (studio.making) {
        return engine?.megabytes
            ? t('settingsVoiceStudio.isWorkingOnItThe', { label: engine.label, megabytes: engine.megabytes })
            : t('settingsVoiceStudio.workingOnIt');
    }
    if (latest) return paceOf(latest);
    return engine && !engine.local
        ? t('settingsVoiceStudio.eachTakeIsARequest', { label: engine.label })
        : t('settingsVoiceStudio.pressPlayOrCtrlEnter');
}

function BigPlay({ busy, disabled, onClick }) {
    return (
        <button
            type="button" onClick={onClick} disabled={disabled || busy} aria-label={t('settingsVoiceStudio.hearIt')}
            className="grid h-14 w-14 shrink-0 place-items-center rounded-full bg-[color:var(--vital)] text-white transition-[transform,filter,opacity] duration-150 ease-out hover:brightness-110 active:scale-95 disabled:pointer-events-none disabled:opacity-50"
            style={{ boxShadow: '0 6px 28px -6px color-mix(in srgb, var(--vital) 70%, transparent)' }}
        >
            {busy ? <Loader2 size={22} className="animate-spin" /> : <Play size={22} className="ml-0.5 fill-current" />}
        </button>
    );
}

function Take({ take, cast, audio, worn, onPlay, onWear, onDrop }) {
    const mood = MOODS.find((m) => m.id === take.mood && m.id);
    const style = take.settings.voice || {};
    const about = [mood?.label, style.speed && style.speed !== 1 ? `${style.speed}×` : null, style.pitch ? `${style.pitch > 0 ? '+' : ''}${style.pitch} ${t('settingsVoiceStudio.semitones')}` : null]
        .filter(Boolean).join(' · ');
    return (
        <div className={cn('flex items-center gap-2.5 rounded-b2 border p-2 pr-2.5', worn ? 'border-line-strong bg-fill-2' : 'border-line bg-fill')}>
            <IconButton size="sm" label={audio ? t('common.stop') : t('settingsVoiceStudio.playThisTake')} variant="glass" onClick={onPlay}>
                {audio ? <Pause size={12} className="fill-current" /> : <Play size={12} className="ml-px fill-current" />}
            </IconButton>
            <div className="w-32 min-w-0 sm:w-44">
                <p className="truncate text-[12px] font-semibold text-text">{cast.voice || cast.engine}</p>
                <p className="truncate text-[10px] text-faint">{[cast.engine, about].filter(Boolean).join(' · ')}</p>
            </div>
            <Wave take={take} playing={audio} className="h-7 min-w-0 flex-1" onSeek={onPlay} />
            <span className="hidden w-14 shrink-0 text-right font-mono text-[10px] tabular-nums text-faint sm:block">{t('common.ms2', { ms: take.ms })}</span>
            {worn
                ? <span className="w-7 shrink-0 text-center text-[10px] text-faint" title={t('settingsVoiceStudio.theseAreTheSettingsOn')}>{t('settingsVoiceStudio.on')}</span>
                : <IconButton size="sm" label={t('settingsVoiceStudio.useTheseSettings')} onClick={onWear}><Undo2 size={13} /></IconButton>}
            <a
                href={take.url} download={`${cast.voice || cast.engine}.wav`} title={t('settingsVoiceStudio.download')} aria-label={t('settingsVoiceStudio.download')}
                className="hidden h-7 w-7 shrink-0 place-items-center rounded-b1 text-dim transition-colors hover:bg-fill-2 hover:text-text sm:grid"
            >
                <Download size={13} />
            </a>
            <IconButton size="sm" label={t('settingsVoiceStudio.forgetThisTake')} onClick={onDrop}><X size={13} /></IconButton>
        </div>
    );
}

/** The take as bars, filled as far as it has been played. Clicking starts it. */
function Wave({ take, playing, className, onSeek }) {
    const played = useRef(null);
    useEffect(() => {
        const cover = played.current;
        if (!playing) {
            cover.style.clipPath = 'inset(0 100% 0 0)';
            return undefined;
        }
        let frame = 0;
        const follow = () => {
            const at = playing.duration ? playing.currentTime / playing.duration : 0;
            cover.style.clipPath = `inset(0 ${100 - at * 100}% 0 0)`;
            frame = requestAnimationFrame(follow);
        };
        follow();
        return () => cancelAnimationFrame(frame);
    }, [playing]);

    return (
        <div className={cn('relative cursor-pointer', className)} onClick={onSeek} aria-hidden>
            <Bars peaks={take.peaks} color="var(--text-faint)" />
            <div ref={played} className="absolute inset-0"><Bars peaks={take.peaks} color="var(--vital)" /></div>
        </div>
    );
}

function Bars({ peaks, color }) {
    return (
        <svg viewBox={`0 0 ${peaks.length * 3} 100`} preserveAspectRatio="none" className="h-full w-full" fill={color}>
            {peaks.map((peak, i) => {
                const height = Math.max(4, peak * 100);
                return <rect key={i} x={i * 3 + 0.5} y={(100 - height) / 2} width={2} height={height} rx={1} />;
            })}
        </svg>
    );
}

/** The little play button next to a voice: hear it, without choosing it. `own` says `line` and not what is written in the studio. */
export function HearButton({ studio, line, changes, id, label, own = false }) {
    const busy = studio.making === id;
    return (
        <IconButton size="sm" label={label} onClick={() => studio.hear(own ? line : studio.text ?? line, changes, id)}>
            {busy ? <Loader2 size={13} className="animate-spin" /> : <Play size={12} className="ml-px fill-current" />}
        </IconButton>
    );
}
