import React, { useMemo } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { AnimatePresence, motion } from 'framer-motion';
import {
    ArrowLeft, BookOpen, BrainCircuit, ChevronRight, Headphones, Menu, Moon, Radio, Search, Square, Sun, SunMoon, Zap,
} from 'lucide-react';
import { cn } from '../lib/cn';
import { compact } from '../lib/format';
import { whereAmI } from '../lib/wayfinding';
import { useBrain } from '../state/BrainProvider';
import { useAppearance } from '../state/AppearanceProvider';
import { useToast } from '../state/ToastProvider';
import { useVoice } from '../state/VoiceProvider';
import { Glass } from './glass/Glass';
import { Button, IconButton } from './ui/controls';
import { AnimatedIcon, CountUp } from './motion/effects';
import { UpdatePill } from './maintenance/UpdatePill';
import { changeText } from '../lib/memoryModel';
import { t } from '../i18n/index.js';
import { useLanguage } from '../i18n/useLanguage';

/** Sleeping · Speaking · Thinking · Awake — derived once, shown everywhere. */
export function usePresence() {
    const { events, status, isSpeaking, isSleeping, isMovingMemory, thinking } = useBrain();
    useLanguage();

    return (() => {
        if (isMovingMemory) return { key: 'moving', label: t('memoryBanner.movingHerMemory'), detail: changeText(status?.memory_change), color: 'var(--flux-think)', icon: BrainCircuit, motion: 'breathe' };
        if (isSleeping) return { key: 'sleeping', label: t('topBar.sleeping'), detail: events.find((e) => e.source === 'dream')?.message || t('topBar.goingBackOverTheDay'), color: 'var(--flux-think)', icon: Moon, motion: 'breathe' };
        if (isSpeaking) return { key: 'speaking', label: t('topBar.speaking'), detail: t('topBar.audioIsGoingOut'), color: 'var(--vital)', icon: Radio, motion: 'pulse' };

        if (thinking) {
            return { key: 'thinking', label: t('common.thinking'), detail: thinking.message?.slice(0, 60) || '', color: 'var(--flux-think)', icon: Zap, motion: 'pulse' };
        }
        return { key: 'listening', label: t('topBar.awake'), detail: t('topBar.saySomethingOrLetHer'), color: 'var(--flux-in)', icon: Radio, motion: 'breathe' };
    })();
}

/**
 * What fits is decided by the width of the bar, not of the window (`@…/bar`): beside
 * the open sidebar a 1280px window leaves it 1000px, and window breakpoints let the
 * controls run over the title. The name of the page is the last thing to give way.
 */
export function TopBar({ onOpenMenu, onOpenPalette }) {
    const { events, isSpeaking, isSleeping, isMovingMemory, activeSkills, interrupt, toggleSleep, connection, streaming } = useBrain();
    const { settings, toggleTheme } = useAppearance();
    const toast = useToast();
    const presence = usePresence();
    const voice = useVoice();
    const onCompanion = useLocation().pathname.startsWith('/dashboard/companion');

    const sessionTokens = useMemo(() => {
        const cost = events.find((e) => e.source === 'cost');
        return cost?.metadata?.session_tokens ?? null;
    }, [events]);

    const run = (action, failure) => async () => {
        try {
            await action();
        } catch (e) {
            toast.error(failure, e.message);
        }
    };

    return (
        <Glass
            as="header"
            className="@container/bar flex h-14 shrink-0 items-center gap-2 rounded-b3 px-2.5 sm:gap-3 sm:px-3.5"
        >
            <IconButton label={t('topBar.openMenu')} onClick={onOpenMenu} className="lg:hidden">
                <Menu size={17} />
            </IconButton>

            <Whereabouts />

            <div className="ml-auto flex shrink-0 items-center gap-1 @3xl/bar:gap-2">
                <UpdatePill />

                <span
                    title={`${presence.label}: ${presence.detail}${activeSkills.length ? ` · ${t('topBar.abilitiesRunning', { count: activeSkills.length })}` : ''}`}
                    className="inline-flex max-w-[16rem] shrink-0 items-center gap-2 rounded-full border-line p-1 @lg/bar:border @lg/bar:pr-3"
                >
                    <span
                        className="grid h-6 w-6 shrink-0 place-items-center rounded-full"
                        style={{ background: `color-mix(in srgb, ${presence.color} 16%, transparent)`, color: presence.color }}
                    >
                        <AnimatedIcon icon={presence.icon} state={presence.motion} size={12} />
                    </span>
                    <span className="hidden min-w-0 @lg/bar:block">
                        <span className="block font-display text-[12px] font-semibold leading-none text-text">{presence.label}</span>
                        <span className="mt-0.5 hidden truncate text-[11px] leading-[1.25] text-faint @7xl/bar:block">{presence.detail}</span>
                    </span>
                </span>

                {/* the companion screen has the whole control */}
                {!onCompanion && (voice.status === 'here' || voice.status === 'connecting') && (
                    <Button
                        variant="outline"
                        size="sm"
                        onClick={voice.release}
                        title={t('topBar.herVoicePlaysInThis')}
                        aria-label={t('topBar.herVoicePlaysInThis')}
                        className="@max-3xl/bar:px-2.5"
                    >
                        <Headphones size={13} />
                        <span className="hidden @5xl/bar:inline">
                            {voice.status === 'here' ? t('topBar.heardHere') : t('topBar.reconnectingVoice')}
                        </span>
                    </Button>
                )}

                {sessionTokens > 0 && (
                    <span
                        title={t('topBar.tokensUsedByHerModel')}
                        className="hidden items-center gap-1.5 rounded-full border border-line px-2.5 py-1 font-mono text-[11px] text-dim @min-[90rem]/bar:inline-flex"
                    >
                        <CountUp value={sessionTokens} format={compact} />
                        <span className="text-faint">{t('topBar.tokensThisRun')}</span>
                    </span>
                )}

                <span
                    className={cn(
                        'hidden items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1 text-[11px] font-medium',
                        // while all is well it is only for whoever has the room for it
                        connection === 'online' && streaming ? '@min-[90rem]/bar:inline-flex' : '@3xl/bar:inline-flex',
                    )}
                    style={connection === 'online'
                        ? { color: 'var(--flux-act)', borderColor: 'color-mix(in srgb, var(--flux-act) 30%, transparent)' }
                        : { color: 'var(--flux-err)', borderColor: 'color-mix(in srgb, var(--flux-err) 34%, transparent)' }}
                >
                    <span className="h-1.5 w-1.5 rounded-full bg-current" />
                    <span className="inline-block first-letter:uppercase">
                        {connection === 'online' ? (streaming ? t('topBar.live') : t('topBar.polling')) : t('topBar.offline')}
                    </span>
                </span>

                <AnimatePresence>
                    {isSpeaking && (
                        <motion.div
                            initial={{ opacity: 0, scale: 0.9, width: 0 }}
                            animate={{ opacity: 1, scale: 1, width: 'auto' }}
                            exit={{ opacity: 0, scale: 0.9, width: 0 }}
                        >
                            <Button
                                variant="vital"
                                size="sm"
                                aria-label={t('common.stop')}
                                title={t('common.stop')}
                                onClick={run(interrupt, t('common.couldNotInterruptHer'))}
                                className="@max-3xl/bar:px-2.5"
                            >
                                <Square size={11} className="fill-current" />
                                <span className="hidden @3xl/bar:inline">{t('common.stop')}</span>
                            </Button>
                        </motion.div>
                    )}
                </AnimatePresence>

                {/* a moon beside the theme switch read as "dark mode": it says what it does */}
                <button
                    type="button"
                    onClick={run(toggleSleep, isSleeping ? t('common.couldNotWakeHer') : t('common.theDreamPassFailed'))}
                    disabled={isMovingMemory}
                    title={isSleeping ? t('common.wakeHerUp') : t('topBar.putHerToSleepShe')}
                    aria-label={isSleeping ? t('common.wakeHerUp') : t('topBar.putHerToSleepAnd')}
                    className={cn(
                        'inline-flex h-9 shrink-0 items-center gap-1.5 rounded-b2 px-2.5 text-[12px] font-semibold text-dim transition-colors hover:bg-fill-2 hover:text-text disabled:pointer-events-none disabled:opacity-40',
                        // the narrowest phones: the search has it, and the page needs its name
                        '@max-xs/bar:hidden',
                        isSleeping && 'text-[color:var(--flux-think)]',
                    )}
                >
                    {isSleeping ? <Sun size={16} /> : <Moon size={16} />}
                    <span className="hidden @6xl/bar:inline">{isSleeping ? t('topBar.wake') : t('topBar.sleep')}</span>
                </button>

                <PageDocs />

                <button
                    type="button"
                    onClick={onOpenPalette}
                    aria-label={t('topBar.searchAndCommands')}
                    title={t('topBar.searchPagesSettingsAndActions')}
                    className="inline-flex h-9 shrink-0 items-center gap-2 rounded-b2 px-2.5 text-dim transition-colors hover:bg-fill-2 hover:text-text
                               @4xl/bar:w-44 @4xl/bar:border @4xl/bar:border-line @4xl/bar:bg-fill @4xl/bar:hover:border-line-strong @6xl/bar:w-56"
                >
                    <Search size={16} className="shrink-0" />
                    <span className="hidden flex-1 truncate whitespace-nowrap text-left text-[12px] text-faint @4xl/bar:inline">{t('topBar.searchOrJumpTo')}</span>
                    <kbd className="hidden shrink-0 rounded border border-line px-1.5 py-0.5 font-mono text-[11px] text-faint @4xl/bar:inline">
                        {isMac ? '⌘K' : 'Ctrl K'}
                    </kbd>
                </button>

                <IconButton
                    label={settings.theme === 'dark' ? t('topBar.switchToTheLightTheme') : t('topBar.switchToTheDarkTheme')}
                    onClick={toggleTheme}
                    // the command palette has it, and a phone bar has no room to spare
                    className="@max-xl/bar:hidden"
                >
                    <SunMoon size={16} />
                </IconButton>
            </div>
        </Glass>
    );
}

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform || '');

/**
 * Where this screen is, and the way back out of it.
 *
 * Back follows the history when there is one inside the dashboard, and goes one
 * level up when the page was opened directly (a bookmark, a reload): either way
 * the button never leaves the dashboard.
 */
function Whereabouts() {
    const location = useLocation();
    const navigate = useNavigate();
    const here = whereAmI(location.pathname);
    const Icon = here.trail[here.trail.length - 1].icon || here.trail[0].icon;

    const back = () => {
        if (location.key !== 'default' && window.history.length > 1) navigate(-1);
        else navigate(here.up || '/dashboard/companion');
    };

    return (
        <div className="flex min-w-0 items-center gap-1.5 @xl/bar:gap-2.5">
            {here.up && (
                <IconButton label={t('common.back')} onClick={back} variant="outline" size="md">
                    <ArrowLeft size={16} />
                </IconButton>
            )}
            {Icon && (
                <span className="hidden h-8 w-8 shrink-0 place-items-center rounded-b2 bg-fill-2 text-dim @xl/bar:grid">
                    <Icon size={16} />
                </span>
            )}
            <span className="min-w-0">
                <nav aria-label={t('topBar.youAreHere')} className="flex min-w-0 items-center gap-1">
                    {here.trail.map((crumb, index) => {
                        const last = index === here.trail.length - 1;
                        return (
                            <React.Fragment key={crumb.to}>
                                {index > 0 && <ChevronRight size={13} className="shrink-0 text-faint @max-5xl/bar:hidden" />}
                                {last ? (
                                    <span aria-current="page" className="truncate font-display text-[14px] font-semibold leading-tight text-text">
                                        {crumb.label}
                                    </span>
                                ) : (
                                    <Link
                                        to={crumb.to}
                                        className="truncate font-display text-[14px] font-semibold leading-tight text-faint transition-colors hover:text-text @max-5xl/bar:hidden"
                                    >
                                        {crumb.label}
                                    </Link>
                                )}
                            </React.Fragment>
                        );
                    })}
                </nav>
                {here.here.hint && (
                    <span className="mt-0.5 hidden truncate text-[12px] leading-tight text-faint @3xl/bar:block">{here.here.hint}</span>
                )}
            </span>
        </div>
    );
}

/** The page of the docs about this screen, not the docs home. A phone finds it in the search. */
function PageDocs() {
    const location = useLocation();
    const { docs, here } = whereAmI(location.pathname);
    return (
        <a
            href={docs}
            target="_blank"
            rel="noreferrer"
            title={t('topBar.howWorksInTheDocs', { label: here.label })}
            aria-label={t('topBar.docsFor', { label: here.label })}
            className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-b2 px-2.5 @max-xl/bar:hidden text-[12px] font-semibold text-dim transition-colors hover:bg-fill-2 hover:text-text"
        >
            <BookOpen size={16} className="shrink-0" />
            <span className="hidden @6xl/bar:inline">{t('topBar.docs')}</span>
        </a>
    );
}
