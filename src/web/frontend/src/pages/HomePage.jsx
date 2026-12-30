import React, { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { motion } from 'framer-motion';
import {
    ArrowUpRight, Blocks, Brain, Coins, Cpu, Gauge, ListChecks, Radio, Sparkles, Square, Users,
    Volume2, WifiOff,
} from 'lucide-react';
import { API_BASE, api, last } from '../api';
import { cn, fluxOf } from '../lib/cn';
import { clockTime, compact, duration, relativeTime, titleCase } from '../lib/format';
import { eventLine } from '../lib/modelError';
import { useBrain } from '../state/BrainProvider';
import { useToast } from '../state/ToastProvider';
import { usePresence } from '../components/TopBar';
import { HowToStart } from '../components/HowToStart';
import { AttentionFlux } from '../components/AttentionFlux';
import { DreamBanner } from '../components/dreams/DreamBanner';
import { DreamSteps } from '../components/dreams/DreamSteps';
import { StarNudge } from '../components/StarNudge';
import { Glass, MotionGlass } from '../components/glass/Glass';
import { Button } from '../components/ui/controls';
import { Badge, EmptyState, Skeleton } from '../components/ui/feedback';
import { useDream, useLatestDream } from '../hooks/useDreams';
import { useStageConfig } from '../companion/useStageConfig';
import { pollWhileVisible } from '../lib/poll';
import { money, rangeOf, totalOf, within } from '../lib/usage';
import { AnimatedIcon, CountUp, ProgressRing } from '../components/motion/effects';
import { STAGE_FRAME } from '../lib/stageFrame';
import { locale, t } from '../i18n/index.js';
import { said } from '../i18n/engine.js';

export default function HomePage() {
    const { overview, events, isSpeaking, isSleeping, isMovingMemory, connection, interrupt, toggleSleep, refreshOverview } = useBrain();
    const toast = useToast();
    const presence = usePresence();

    const lastSpoken = useMemo(() => events.find((e) => e.category === 'output'), [events]);
    const lastCost = useMemo(() => events.find((e) => e.source === 'cost'), [events]);
    const feed = useMemo(() => events.filter((e) => e.source !== 'attention').slice(0, 9), [events]);

    if (!overview) {
        // skeletons that pulse forever are a lie once we know the brain is gone
        return connection === 'offline'
            ? (
                <Glass quiet className="grid h-full place-items-center rounded-b3">
                    <EmptyState icon={WifiOff} title={t('home.sheIsOff')}>
                        <HowToStart />
                        <span className="mt-5 block">
                            <Button variant="outline" size="sm" onClick={() => refreshOverview()}>{t('common.tryAgain')}</Button>
                        </span>
                    </EmptyState>
                </Glass>
            )
            : <LoadingBento />;
    }

    const { plan, skills, memory, engine, day, context, dream, call_speed: callSpeed } = overview;
    const ctxPct = context?.enabled && context.max_tokens
        ? Math.min(1, context.total_tokens / context.max_tokens)
        : 0;
    const enabledSkills = skills.filter((s) => s.enabled);
    const progress = plan.total ? plan.closed / plan.total : 0;

    const guard = (action, failure) => async () => {
        try { await action(); } catch (e) { toast.error(failure, e.message); }
    };

    return (
        <div className="h-full overflow-y-auto pb-2 pr-0.5">
            <MeetHerBanner />
            <DreamBanner />
            <motion.div
                variants={TILES}
                initial="hidden"
                animate="show"
                className="grid auto-rows-min grid-cols-1 gap-2.5 md:grid-cols-6 xl:grid-cols-12"
            >

                {/* --- the hero: is she alive, and what is she doing --- */}
                <Tile className="md:col-span-6 xl:col-span-5 xl:row-span-2">
                    <div className="flex h-full flex-col">
                        <HeroBody />
                        <div className="flex items-start gap-3">
                            <span
                                className="grid h-11 w-11 shrink-0 place-items-center rounded-b2"
                                style={{
                                    background: `color-mix(in srgb, ${presence.color} 16%, transparent)`,
                                    color: presence.color,
                                }}
                            >
                                <AnimatedIcon icon={presence.icon} state={presence.motion} size={19} />
                            </span>
                            <div className="min-w-0 flex-1">
                                <p className="eyebrow text-faint">{t('common.rightNow')}</p>
                                <h2 className="font-display text-2xl font-bold leading-tight text-text">
                                    {presence.label}
                                </h2>
                            </div>
                            <Badge color={presence.color} dot>{isMovingMemory ? t('memoryBanner.standingStill') : isSleeping ? t('home.asleep') : t('home.awake')}</Badge>
                        </div>

                        {isSleeping ? <DreamNow /> : (
                            <>
                                <p className="mt-4 min-h-[3.2em] text-[13px] leading-relaxed text-dim">
                                    {lastSpoken
                                        ? <>“{lastSpoken.message}”</>
                                        : t('home.sheHasNotSaidAnything')}
                                </p>
                                {lastSpoken && (
                                    <p className="mt-1 font-mono text-[11px] text-faint">
                                        {t('home.said', { timestamp: relativeTime(lastSpoken.timestamp) })}
                                    </p>
                                )}
                            </>
                        )}

                        <div className="mt-auto grid grid-cols-3 gap-2 pt-5">
                            <MiniStat label={t('home.runningFor')} value={duration(overview?.status?.uptime)} />
                            <MiniStat label={t('days.theDaySoFar')} value={t('home.messages', { count: day.messages })} />
                            <MiniStat label={t('home.abilities')} value={`${enabledSkills.length}/${skills.length}`} />
                        </div>

                        <div className="mt-3 flex flex-wrap gap-2">
                            {isSpeaking && (
                                <Button variant="vital" size="sm" onClick={guard(interrupt, t('common.couldNotInterruptHer'))}>
                                    <Square size={11} className="fill-current" /> {t('home.stopHerTalking')}
                                </Button>
                            )}
                            <Button
                                variant="outline"
                                size="sm"
                                disabled={isMovingMemory}
                                onClick={guard(toggleSleep, isSleeping ? t('common.couldNotWakeHer') : t('common.theDreamPassFailed'))}
                            >
                                {isSleeping ? t('common.wakeHerUp') : t('home.sleepAndConsolidate')}
                            </Button>
                            <Link
                                to="/dashboard/companion"
                                className="inline-flex h-8 items-center gap-1.5 rounded-b1 bg-text px-3 text-xs font-semibold text-bg hover:opacity-90"
                            >
                                {t('home.talkToHer')} <ArrowUpRight size={13} />
                            </Link>
                        </div>
                    </div>
                </Tile>

                {/* --- the signature: what she chose to care about --- */}
                <Tile
                    className="md:col-span-6 xl:col-span-7"
                    title={t('home.attentionGate')}
                    hint={t('home.everythingThatReachedHerAnd')}
                    to="/dashboard/activity"
                    icon={Brain}
                >
                    <AttentionFlux count={64} />
                </Tile>

                {/* --- today --- */}
                <Tile
                    className="md:col-span-3 xl:col-span-4"
                    title={t('common.today')}
                    hint={t('home.whatSheIsWorkingThrough')}
                    to="/dashboard/plan"
                    icon={ListChecks}
                >
                    <div className="flex items-start gap-3.5">
                        <ProgressRing value={progress} size={46}>
                            <span className="tnum font-mono text-[11px] text-dim">
                                {Math.round(progress * 100)}%
                            </span>
                        </ProgressRing>
                        <div className="min-w-0 flex-1">
                            <p className={cn('text-[13px] font-medium leading-snug', plan.directive ? 'text-text' : 'text-faint')}>
                                {plan.directive || t('home.noOrdersForTodayShe')}
                            </p>
                            <p className="mt-1 font-mono text-[11px] text-faint">
                                {t('home.ofClosed', { closed: plan.closed, total: plan.total })}
                            </p>
                        </div>
                    </div>

                    {plan.objectives.length > 0 && (
                        <ul className="mt-3.5 space-y-1.5 border-t border-line pt-3">
                            {plan.objectives.slice(0, 3).map((objective) => (
                                <li key={objective.id} className="flex items-center gap-2.5">
                                    <span
                                        className={cn('h-1.5 w-1.5 shrink-0 rounded-full', objective.status === 'doing' && 'animate-[bea-pulse_1.8s_ease-in-out_infinite]')}
                                        style={{ background: OBJECTIVE_COLOR[objective.status] }}
                                    />
                                    <span className={cn(
                                        'truncate text-xs',
                                        objective.status === 'done' || objective.status === 'dropped'
                                            ? 'text-faint line-through' : 'text-dim',
                                    )}>
                                        {objective.text}
                                    </span>
                                </li>
                            ))}
                        </ul>
                    )}
                </Tile>

                {/* --- what the turns cost --- */}
                <Tile className="md:col-span-3 xl:col-span-3" title={t('home.spend')} hint={t('home.last24Hours')} to="/dashboard/usage" icon={Coins}>
                    <Spend lastCost={lastCost} />
                </Tile>

                {/* --- the live feed --- */}
                <Tile
                    className="md:col-span-6 xl:col-span-8 xl:row-span-2"
                    title={t('home.live')}
                    hint={t('home.perceptionsThoughtsActions')}
                    to="/dashboard/activity"
                    icon={Radio}
                    bodyClassName="min-h-0"
                >
                    {feed.length === 0 ? (
                        <p className="py-8 text-center text-[13px] text-faint">{t('home.nothingHasHappenedYet')}</p>
                    ) : (
                        <ul className="divide-y divide-[color:var(--line)]">
                            {feed.map((event) => {
                                const flux = fluxOf(event);
                                return (
                                    <li key={event.id} className="rise flex items-start gap-3 py-2">
                                        <span className="tnum shrink-0 pt-px font-mono text-[11px] text-faint">
                                            {clockTime(event.timestamp)}
                                        </span>
                                        <span
                                            className="shrink-0 rounded px-1.5 py-0.5 font-mono text-[11px] font-bold"
                                            style={{
                                                color: flux.color,
                                                background: `color-mix(in srgb, ${flux.color} 13%, transparent)`,
                                            }}
                                        >
                                            {flux.label}
                                        </span>
                                        <span className="min-w-0 flex-1 truncate text-xs text-dim">{eventLine(event)}</span>
                                    </li>
                                );
                            })}
                        </ul>
                    )}
                </Tile>

                {/* --- memory --- */}
                <Tile
                    className="md:col-span-3 xl:col-span-4"
                    title={t('common.memory')}
                    hint={t('home.whoSheKnows')}
                    to="/dashboard/memory"
                    icon={Users}
                >
                    <div className="grid grid-cols-3 gap-2">
                        <MiniStat label={t('common.people')} value={<CountUp value={memory.people} />} />
                        <MiniStat label={t('home.seen')} value={<CountUp value={memory.roster} />} />
                        <MiniStat label={t('home.memories')} value={<CountUp value={memory.memories} format={compact} />} />
                    </div>
                    <p className="mt-3 text-[12px] leading-snug text-dim">
                        {memory.rag_ready
                            ? t('home.thingsSheHasWorkedOut', { self_facts: memory.self_facts, hot_facts: memory.hot_facts })
                            : t('home.recallIsOffEnableThe')}
                    </p>
                    <p className="mt-1 font-mono text-[11px] text-faint">
                        {dream?.last_night ? t('home.lastDreamed', { last_night: dream.last_night }) : t('home.sheHasNotDreamtYet')}
                    </p>
                </Tile>

                {/* --- engine --- */}
                <Tile className="md:col-span-3 xl:col-span-4" title={t('common.engine')} to="/dashboard/settings/engine" icon={Cpu}>
                    <dl className="space-y-2">
                        <EngineRow label={t('home.thinksWith')} value={engine.model || '—'} sub={engine.llm_provider} />
                        <EngineRow label={t('home.speaksWith')} value={engine.tts_provider} icon={Volume2} />
                        <EngineRow label={t('home.hearsWith')} value={engine.stt_provider} />
                        <EngineRow
                            label="OBS"
                            value={engine.obs_connected ? t('home.connected') : t('home.notConnected')}
                            tone={engine.obs_connected ? 'var(--flux-act)' : 'var(--flux-mute)'}
                        />
                    </dl>
                </Tile>

                {/* --- context window --- */}
                <Tile className="md:col-span-3 xl:col-span-4" title={t('home.context')} hint={t('home.theOneSlidingWindow')} icon={Brain}>
                    {context?.enabled ? (
                        <ContextTile context={context} pct={ctxPct} />
                    ) : (
                        <p className="text-[12px] leading-snug text-faint">{t('home.theMindIsNotRunning')}</p>
                    )}
                </Tile>

                {/* --- call speed --- */}
                <Tile
                    className="md:col-span-6 xl:col-span-4"
                    title={t('home.callSpeed')}
                    hint={callSpeed?.turns ? t('home.lastAnswersInACall', { turns: callSpeed.turns }) : t('home.fromTheyStopToShe')}
                    to="/dashboard/settings/engine"
                    icon={Gauge}
                >
                    <CallSpeed speed={callSpeed} />
                </Tile>

                {/* --- abilities --- */}
                <Tile
                    className="md:col-span-6 xl:col-span-12"
                    title={t('home.abilities')}
                    hint={t('home.ofOn', { count: enabledSkills.length, total: skills.length })}
                    to="/dashboard/skills"
                    icon={Blocks}
                >
                    <div className="flex flex-wrap gap-1.5">
                        {skills.map((skill) => (
                            <span
                                key={skill.name}
                                className={cn(
                                    'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[12px] font-medium',
                                    skill.enabled ? 'text-text' : 'text-faint',
                                )}
                                style={{
                                    borderColor: skill.active
                                        ? 'color-mix(in srgb, var(--flux-act) 40%, transparent)'
                                        : 'var(--line)',
                                    background: skill.active
                                        ? 'color-mix(in srgb, var(--flux-act) 10%, transparent)'
                                        : 'transparent',
                                }}
                            >
                                <span
                                    className={cn('h-1.5 w-1.5 rounded-full', skill.active && 'animate-[bea-pulse_2s_ease-in-out_infinite]')}
                                    style={{ background: skill.active ? 'var(--flux-act)' : skill.enabled ? 'var(--text-dim)' : 'var(--flux-mute)' }}
                                />
                                {titleCase(skill.name)}
                            </span>
                        ))}
                    </div>
                </Tile>
            </motion.div>
            <StarNudge />
        </div>
    );
}

const spentToday = (data) => totalOf(within(data.rows, rangeOf('day'), data.now));

/** The last day, restarts included: the run's own counter starts again from zero. */
function Spend({ lastCost }) {
    const [total, setTotal] = useState(() => {
        const data = last(() => api.usage(rangeOf('day').hours));
        return data ? spentToday(data) : null;
    });

    useEffect(() => {
        const gone = new AbortController();
        const range = rangeOf('day');
        const read = () => api.usage(range.hours, gone.signal)
            .then((data) => setTotal(spentToday(data)))
            .catch(() => { /* the usage page says why */ });
        read();
        const stop = pollWhileVisible(read, 60_000);
        return () => { gone.abort(); stop(); };
    }, []);

    if (!total) return <Skeleton className="h-12" />;
    return (
        <>
            <p className="font-display text-3xl font-bold leading-none text-text">
                <CountUp value={total.total} format={compact} />
                <span className="ml-1.5 font-sans text-xs font-medium text-faint">{t('home.tokens')}</span>
            </p>
            {total.priced > 0 && (
                <p className="tnum mt-1.5 font-mono text-[12px] text-dim">{t('home.onOpenrouter', { cost: money(total.cost) })}</p>
            )}
            <p className="mt-2 text-[12px] leading-snug text-dim">
                {total.calls
                    ? t('home.callsToTheModel', { count: total.calls, calls: total.calls.toLocaleString(locale()) })
                    : t('home.noCallToAModel')}
                {lastCost && ` ${t('home.lastTurnTookTokens', { tokens: compact(lastCost.metadata.tokens) })}`}
            </p>
        </>
    );
}

const OBJECTIVE_COLOR = {
    todo: 'var(--text-faint)',
    doing: 'var(--vital)',
    done: 'var(--flux-act)',
    dropped: 'var(--flux-mute)',
};

/** What she is dreaming, as it happens. */
function DreamNow() {
    const latest = useLatestDream();
    const { dream } = useDream(latest?.status === 'running' ? latest.id : 0);
    return (
        <div className="mt-4 min-h-[3.2em]">
            {dream?.steps.length
                ? <DreamSteps steps={dream.steps.slice(-4)} live />
                : <p className="text-[13px] leading-relaxed text-dim">{t('home.sheHasJustFallenAsleep')}</p>}
            <Link
                to="/dashboard/dreams"
                className="mt-3 inline-flex items-center gap-1 text-[12px] font-medium text-dim transition-colors hover:text-text"
            >
                {t('home.watchTheWholeDream')}
            </Link>
        </div>
    );
}

/** Her, when there is somebody to draw. Mounted only with this page, so it costs nothing elsewhere. */
function HeroBody() {
    const { name } = useBrain();
    const [stage] = useStageConfig();
    if (!stage || stage.companion_body === 'none') return null;
    return (
        <Link
            to="/dashboard/companion"
            aria-label={t('home.talkTo', { name })}
            className="relative mb-4 block h-56 shrink-0 overflow-hidden rounded-b2 border border-line bg-sunken xl:h-auto xl:min-h-56 xl:flex-1"
        >
            <iframe
                key={stage.companion_body}
                title={t('home.sAvatar', { name })}
                src={`${API_BASE}/stage?view=companion`}
                tabIndex={-1}
                className="pointer-events-none absolute inset-0 h-full w-full border-0"
                style={STAGE_FRAME}
            />
        </Link>
    );
}

// the grid starts the tiles one after another instead of all at once
const TILES = { show: { transition: { staggerChildren: 0.045 } } };
const TILE = {
    hidden: { y: 10 },
    show: { y: 0, transition: { duration: 0.34, ease: [0.16, 1, 0.3, 1] } },
};
const TILE_FADE = {
    hidden: { opacity: 0 },
    show: { opacity: 1, transition: { duration: 0.34, ease: [0.16, 1, 0.3, 1] } },
};

function Tile({ title, hint, to, icon: Icon, children, className, bodyClassName }) {
    const head = (title || Icon) && (
        <div className="mb-3.5 flex items-center gap-2.5">
            {Icon && <Icon size={14} className="shrink-0 text-faint" />}
            <div className="min-w-0 flex-1">
                <h3 className="truncate font-display text-[13px] font-semibold text-text">{title}</h3>
                {hint && <p className="truncate text-[12px] text-faint">{hint}</p>}
            </div>
            {to && <ArrowUpRight size={14} className="shrink-0 text-faint transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5" />}
        </div>
    );

    const body = (
        <>
            {head}
            <div className={cn('flex-1', bodyClassName)}>{children}</div>
        </>
    );

    return (
        // The wrapper slides, the pane fades itself: fading the wrapper would hide
        // the pane's frost until the fade was over, and moving the pane would
        // fight its own hover lift.
        <motion.div variants={TILE} className={className}>
            <MotionGlass
                variants={TILE_FADE}
                quiet
                className={cn(
                    'group flex h-full flex-col',
                    to && 'tile-link hover:border-line-strong hover:bg-fill-2',
                )}
            >
                {to
                    ? <Link to={to} className="flex h-full flex-col rounded-[inherit] p-4">{body}</Link>
                    : <div className="flex h-full flex-col p-4">{body}</div>}
            </MotionGlass>
        </motion.div>
    );
}

function MiniStat({ label, value }) {
    return (
        <div className="rounded-b2 border border-line bg-fill px-2.5 py-2">
            <p className="truncate eyebrow text-faint">{label}</p>
            <p className="tnum mt-0.5 truncate font-display text-sm font-semibold text-text">{value}</p>
        </div>
    );
}

function ContextTile({ context, pct }) {
    const triggerPct = context.max_tokens && context.trigger_tokens
        ? context.trigger_tokens / context.max_tokens
        : null;
    const state = !context.handoff_enabled
        ? t('home.theHandoffIsOffThe')
        : context.handoff_running
            ? t('home.handingOffToTheNext')
            : context.over_max
                ? t('home.pastTheCeilingTrimmingThe')
                : context.needs_handoff
                    ? t('home.pastTheTriggerTheHandoff')
                    : context.handoff_swaps
                        ? t('home.handedOffTheWindowBreathes', { handoff_swaps: context.handoff_swaps })
                        : t('home.fillingUpTheHandoffStarts');
    const bridge = (context.last_prose || '').split('\n')[0];
    return (
        <div>
            <ProgressRing value={pct} marker={triggerPct} size={46}>
                <span className="tnum font-mono text-[11px] text-dim">
                    {Math.round(pct * 100)}%
                </span>
            </ProgressRing>
            <p className="mt-2 font-mono text-[11px] text-faint">
                {t('home.ofTokens', { total_tokens: compact(context.total_tokens), max_tokens: compact(context.max_tokens) })}
                {context.trigger_tokens ? ` · ${t('home.triggerAt', { trigger_tokens: compact(context.trigger_tokens) })}` : ''}
            </p>
            <p className="mt-1 text-[12px] leading-snug text-dim">{state}</p>
            {context.valve_evicted_tokens > 0 && (
                <p className="mt-1 font-mono text-[11px] text-faint">
                    {t('home.tokensTrimmedAtTheCeiling', { valve_evicted_tokens: compact(context.valve_evicted_tokens) })}
                </p>
            )}
            {bridge && (
                <p className="mt-1 truncate text-[12px] italic leading-snug text-faint" title={context.last_prose}>
                    “{bridge}”
                </p>
            )}
        </div>
    );
}

// the part of the turn each stage belongs to, in the colours the activity feed uses
const STAGE_TONE = {
    heard: 'var(--flux-in)',
    stt: 'var(--flux-in)',
    mind: 'var(--flux-think)',
    tts: 'var(--flux-out)',
};

function CallSpeed({ speed }) {
    if (!speed?.turns) {
        return (
            <p className="text-[12px] leading-snug text-faint">
                {t('home.nothingMeasuredYetAfterShe')}
            </p>
        );
    }
    const total = Math.max(1, speed.stages.reduce((sum, s) => sum + s.ms, 0));
    const slow = speed.slow || [];
    return (
        <div>
            <p className="tnum font-display text-2xl font-semibold text-text">
                {(speed.first_sound_ms / 1000).toFixed(1)} s
                <span className="ml-2 text-[12px] font-normal text-faint">{t('home.typicalWaitForHerFirst')}</span>
            </p>
            <div
                className="mt-3 flex h-2.5 w-full gap-0.5 overflow-hidden rounded-full"
                role="img"
                aria-label={speed.stages.map((s) => `${said(s.label)} ${s.ms} ms`).join(', ')}
            >
                {speed.stages.filter((s) => s.ms > 0).map((s) => (
                    <span
                        key={s.stage}
                        title={t('home.ms', { label: said(s.label), ms: s.ms })}
                        className="h-full first:rounded-l-full last:rounded-r-full"
                        style={{
                            width: `${(s.ms / total) * 100}%`,
                            background: s.slow ? 'var(--flux-err)' : (STAGE_TONE[s.stage] || 'var(--flux-mute)'),
                            opacity: s.slow || STAGE_TONE[s.stage] ? 1 : 0.5,
                        }}
                    />
                ))}
            </div>
            <dl className="mt-2 grid grid-cols-3 gap-x-3 gap-y-1">
                {speed.stages.filter((s) => STAGE_TONE[s.stage]).map((s) => (
                    <div key={s.stage} className="flex items-baseline justify-between gap-2">
                        <dt className="truncate text-[12px] text-faint">{said(s.label)}</dt>
                        <dd className="tnum font-mono text-[12px]" style={{ color: s.slow ? 'var(--flux-err)' : 'var(--text-dim)' }}>
                            {t('common.ms2', { ms: s.ms })}
                        </dd>
                    </div>
                ))}
            </dl>
            {slow.length > 0 ? (
                <ul className="mt-3 space-y-1.5">
                    {slow.map((s) => (
                        <li key={s.stage} className="text-[12px] leading-snug text-dim">
                            <span className="font-medium" style={{ color: 'var(--flux-err)' }}>{t('home.slow', { label: said(s.label) })}</span> {s.advice}
                        </li>
                    ))}
                </ul>
            ) : (
                <p className="mt-3 text-[12px] leading-snug text-faint">{t('home.noPartOfHerAnswer')}</p>
            )}
        </div>
    );
}

function EngineRow({ label, value, sub, tone }) {
    return (
        <div className="flex items-baseline gap-3">
            <dt className="shrink-0 text-[12px] text-faint">{label}</dt>
            <dd className="ml-auto min-w-0 truncate text-right">
                <span className="block truncate font-mono text-[12px]" style={{ color: tone || 'var(--text)' }}>
                    {value}
                </span>
                {sub && <span className="block truncate text-[11px] text-faint">{sub}</span>}
            </dd>
        </div>
    );
}

function LoadingBento() {
    return (
        <div className="grid auto-rows-min grid-cols-1 gap-2.5 md:grid-cols-6 xl:grid-cols-12">
            <Skeleton className="h-64 md:col-span-6 xl:col-span-5 xl:row-span-2" />
            <Skeleton className="h-40 md:col-span-6 xl:col-span-7" />
            <Skeleton className="h-40 md:col-span-3 xl:col-span-4" />
            <Skeleton className="h-40 md:col-span-3 xl:col-span-3" />
            <Skeleton className="h-56 md:col-span-6 xl:col-span-8" />
            <Skeleton className="h-40 md:col-span-3 xl:col-span-4" />
        </div>
    );
}


/**
 * The one thing a fresh install is missing.
 *
 * The setup script arms the plumbing and never asks who she is, so without
 * this almost everyone runs the shipped character forever. It shows once,
 * closes for good, and never blocks the dashboard behind it.
 */
function MeetHerBanner() {
    const [needed, setNeeded] = useState(() => Boolean(last(() => api.onboarding())?.needed));
    const navigate = useNavigate();

    useEffect(() => {
        let alive = true;
        api.onboarding()
            .then((data) => { if (alive) setNeeded(Boolean(data.needed)); })
            .catch(() => { /* a missing banner is not worth an error */ });
        return () => { alive = false; };
    }, []);

    const dismiss = async () => {
        setNeeded(false);
        try { await api.skipOnboarding(); } catch { /* nothing to recover */ }
    };

    if (!needed) return null;

    return (
        <Glass quiet className="mb-2.5 flex flex-wrap items-center justify-between gap-3 rounded-b3 p-4">
            <div className="min-w-0">
                <h2 className="font-display text-[13px] font-semibold text-text">
                    {t('home.makeHerYours')}
                </h2>
                <p className="mt-1 text-[12px] leading-snug text-faint">
                    {t('home.sheHasTheCharacterShe')}
                </p>
            </div>
            <div className="flex shrink-0 items-center gap-2">
                <Button variant="ghost" size="sm" onClick={dismiss}>{t('common.notNow')}</Button>
                <Button variant="primary" size="sm" onClick={() => navigate('/dashboard/onboarding')}>
                    <Sparkles size={13} /> {t('home.answerThem')}
                </Button>
            </div>
        </Glass>
    );
}
