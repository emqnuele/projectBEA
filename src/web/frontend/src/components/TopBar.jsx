import React, { useMemo } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { AnimatePresence, motion } from 'framer-motion';
import {
    ArrowLeft, BookOpen, ChevronRight, Headphones, Menu, Moon, Radio, Search, Square, Sun, SunMoon, Zap,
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
import { t } from '../i18n/index.js';
import { useLanguage } from '../i18n/useLanguage';

/** Sleeping · Speaking · Thinking · Awake — derived once, shown everywhere. */
export function usePresence() {
    const { events, isSpeaking, isSleeping, now } = useBrain();
    useLanguage();

    return (() => {
        if (isSleeping) return { key: 'sleeping', label: t('topBar.sleeping'), detail: events.find((e) => e.source === 'dream')?.message || t('topBar.goingBackOverTheDay'), color: 'var(--flux-think)', icon: Moon, motion: 'breathe' };
        if (isSpeaking) return { key: 'speaking', label: t('topBar.speaking'), detail: t('topBar.audioIsGoingOut'), color: 'var(--vital)', icon: Radio, motion: 'pulse' };

        const latest = events.find((e) => e.source !== 'attention');
        const fresh = latest && now - latest.timestamp < 6;
        if (fresh && (latest.category === 'thought' || latest.category === 'input')) {
            return { key: 'thinking', label: t('common.thinking'), detail: latest.message?.slice(0, 60) || '', color: 'var(--flux-think)', icon: Zap, motion: 'pulse' };
        }
        return { key: 'listening', label: t('topBar.awake'), detail: t('topBar.saySomethingOrLetHer'), color: 'var(--flux-in)', icon: Radio, motion: 'breathe' };
    })();
}

export function TopBar({ onOpenMenu, onOpenPalette }) {
    const { events, isSpeaking, isSleeping, activeSkills, interrupt, toggleSleep, connection, streaming } = useBrain();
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
            className="flex h-14 shrink-0 items-center gap-2 rounded-b3 px-2.5 sm:gap-3 sm:px-3.5"
        >
            <IconButton label={t('topBar.openMenu')} onClick={onOpenMenu} className="lg:hidden">
                <Menu size={17} />
            </IconButton>

            <Whereabouts />

            <div className="ml-auto flex shrink-0 items-center gap-1 sm:gap-2">
                <UpdatePill />

                <span
                    title={`${presence.label}: ${presence.detail}${activeSkills.length ? ` · ${t('topBar.abilitiesRunning', { count: activeSkills.length })}` : ''}`}
                    className="inline-flex max-w-[16rem] shrink-0 items-center gap-2 rounded-full border-line p-1 sm:border sm:pr-3"
                >
                    <span
                        className="grid h-6 w-6 shrink-0 place-items-center rounded-full"
                        style={{ background: `color-mix(in srgb, ${presence.color} 16%, transparent)`, color: presence.color }}
                    >
                        <AnimatedIcon icon={presence.icon} state={presence.motion} size={12} />
                    </span>
                    <span className="hidden min-w-0 sm:block">
                        <span className="block font-display text-[12px] font-semibold leading-none text-text">{presence.label}</span>
                        <span className="mt-0.5 hidden truncate text-[11px] leading-[1.25] text-faint xl:block">{presence.detail}</span>
                    </span>
                </span>

                {/* the companion screen has the whole control */}
                {!onCompanion && (voice.status === 'here' || voice.status === 'connecting') && (
                    <Button
                        variant="outline"
                        size="sm"
                        onClick={voice.release}
                        title={t('topBar.herVoicePlaysInThis')}
                    >
                        <Headphones size={13} />
                        <span className="hidden md:inline">
                            {voice.status === 'here' ? t('topBar.heardHere') : t('topBar.reconnectingVoice')}
                        </span>
                    </Button>
                )}

                {sessionTokens > 0 && (
                    <span
                        title={t('topBar.tokensUsedByHerModel')}
                        className="hidden items-center gap-1.5 rounded-full border border-line px-2.5 py-1 font-mono text-[11px] text-dim 2xl:inline-flex"
                    >
                        <CountUp value={sessionTokens} format={compact} />
                        <span className="text-faint">{t('topBar.tokensThisRun')}</span>
                    </span>
                )}

                <span
                    className={cn(
                        'hidden items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1 text-[11px] font-medium',
                        // while all is well it is only for whoever has the room for it
                        connection === 'online' && streaming ? '2xl:inline-flex' : 'sm:inline-flex',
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
                            <Button variant="vital" size="sm" onClick={run(interrupt, t('common.couldNotInterruptHer'))}>
                                <Square size={11} className="fill-current" />
                                {t('common.stop')}
                            </Button>
                        </motion.div>
                    )}
                </AnimatePresence>

                {/* a moon beside the theme switch read as "dark mode": it says what it does */}
                <button
                    type="button"
                    onClick={run(toggleSleep, isSleeping ? t('common.couldNotWakeHer') : t('common.theDreamPassFailed'))}
                    title={isSleeping ? t('common.wakeHerUp') : t('topBar.putHerToSleepShe')}
                    aria-label={isSleeping ? t('common.wakeHerUp') : t('topBar.putHerToSleepAnd')}
                    className={cn(
                        'inline-flex h-9 shrink-0 items-center gap-1.5 rounded-b2 px-2.5 text-[12px] font-semibold text-dim transition-colors hover:bg-fill-2 hover:text-text',
                        isSleeping && 'text-[color:var(--flux-think)]',
                    )}
                >
                    {isSleeping ? <Sun size={16} /> : <Moon size={16} />}
                    <span className="hidden xl:inline">{isSleeping ? t('topBar.wake') : t('topBar.sleep')}</span>
                </button>

                <PageDocs />

                <button
                    type="button"
                    onClick={onOpenPalette}
                    aria-label={t('topBar.searchAndCommands')}
                    title={t('topBar.searchPagesSettingsAndActions')}
                    className="inline-flex h-9 shrink-0 items-center gap-2 rounded-b2 px-2.5 text-dim transition-colors hover:bg-fill-2 hover:text-text
                               lg:w-56 lg:border lg:border-line lg:bg-fill lg:hover:border-line-strong"
                >
                    <Search size={16} className="shrink-0" />
                    <span className="hidden flex-1 truncate whitespace-nowrap text-left text-[12px] text-faint lg:inline">{t('topBar.searchOrJumpTo')}</span>
                    <kbd className="hidden shrink-0 rounded border border-line px-1.5 py-0.5 font-mono text-[11px] text-faint lg:inline">
                        {isMac ? '⌘K' : 'Ctrl K'}
                    </kbd>
                </button>

                <IconButton
                    label={settings.theme === 'dark' ? t('topBar.switchToTheLightTheme') : t('topBar.switchToTheDarkTheme')}
                    onClick={toggleTheme}
                    // the command palette has it, and a phone bar has no room to spare
                    className="max-sm:hidden"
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
        <div className="flex min-w-0 items-center gap-1.5 sm:gap-2.5">
            {here.up && (
                <IconButton label={t('common.back')} onClick={back} variant="outline" size="md">
                    <ArrowLeft size={16} />
                </IconButton>
            )}
            {Icon && (
                <span className="hidden h-8 w-8 shrink-0 place-items-center rounded-b2 bg-fill-2 text-dim sm:grid">
                    <Icon size={16} />
                </span>
            )}
            <span className="min-w-0">
                <nav aria-label={t('topBar.youAreHere')} className="flex min-w-0 items-center gap-1">
                    {here.trail.map((crumb, index) => {
                        const last = index === here.trail.length - 1;
                        return (
                            <React.Fragment key={crumb.to}>
                                {index > 0 && <ChevronRight size={13} className="shrink-0 text-faint max-sm:hidden" />}
                                {last ? (
                                    <span aria-current="page" className="truncate font-display text-[14px] font-semibold leading-none text-text">
                                        {crumb.label}
                                    </span>
                                ) : (
                                    <Link
                                        to={crumb.to}
                                        className="shrink-0 font-display text-[14px] font-semibold leading-none text-faint transition-colors hover:text-text max-sm:hidden"
                                    >
                                        {crumb.label}
                                    </Link>
                                )}
                            </React.Fragment>
                        );
                    })}
                </nav>
                {here.here.hint && (
                    <span className="mt-1 hidden truncate text-[12px] leading-none text-faint md:block">{here.here.hint}</span>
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
            className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-b2 px-2.5 max-sm:hidden text-[12px] font-semibold text-dim transition-colors hover:bg-fill-2 hover:text-text"
        >
            <BookOpen size={16} className="shrink-0" />
            <span className="hidden xl:inline">{t('topBar.docs')}</span>
        </a>
    );
}
