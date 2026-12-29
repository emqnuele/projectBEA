import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowUpRight, BookOpen, Download, Hand, Square, Terminal } from 'lucide-react';
import { api, last } from '../../api';
import { docsPage, LINKS } from '../../lib/links';
import { useMinecraftConsole } from '../../state/ConsoleProvider';
import { Glass } from '../glass/Glass';
import { Button } from '../ui/controls';
import { Badge } from '../ui/feedback';
import { useToast } from '../../state/ToastProvider';
import { t } from '../../i18n/index.js';
import { Rich } from '../../i18n/Rich';

const POLL_MS = 2000;

// only three answers: busy, idle, or not there at all
const STATES = {
    busy: { get label() { return t('gamePanel.playing'); }, color: 'var(--flux-act)' },
    idle: { get label() { return t('gamePanel.standingStill'); }, color: 'var(--text-dim)' },
    off: { get label() { return t('gamePanel.notInTheGame'); }, color: 'var(--text-dim)' },
};

function elapsed(seconds) {
    const whole = Math.max(0, Math.round(seconds || 0));
    if (whole < 60) return `${whole}s`;
    return `${Math.floor(whole / 60)}m ${String(whole % 60).padStart(2, '0')}s`;
}

/**
 * What she is doing in the game right now, and the one way to override it.
 *
 * It reads the same things her own frame carries — the action in her hands,
 * how long it has been going, the last one she finished — so the dashboard
 * and she can never be looking at different games.
 */
export default function GamePanel() {
    const [now, setNow] = useState(() => last(() => api.minecraftNow()) ?? null);
    const [busy, setBusy] = useState(false);
    const mounted = useRef(true);
    const toast = useToast();
    const gameConsole = useMinecraftConsole();

    const read = useCallback(async () => {
        try {
            const next = await api.minecraftNow();
            if (mounted.current) setNow(next);
        } catch {
            // the engine is restarting or the page is stale; the next tick answers
        }
    }, []);

    useEffect(() => {
        mounted.current = true;
        read();
        const timer = setInterval(read, POLL_MS);
        return () => { mounted.current = false; clearInterval(timer); };
    }, [read]);

    const act = async (run, failure) => {
        setBusy(true);
        try {
            await run();
            await read();
        } catch (e) {
            toast.error(failure, e.message);
        } finally {
            if (mounted.current) setBusy(false);
        }
    };

    const playing = Boolean(now?.active);
    const doing = playing && Boolean(now?.doing);
    const state = !playing ? STATES.off : doing ? STATES.busy : STATES.idle;

    return (
        <Glass quiet className="mb-2.5 rounded-b3 p-4 sm:p-5">
            <div className="mb-3 flex flex-wrap items-center gap-3">
                <h2 className="mr-auto font-display text-[13px] font-semibold text-text">{t('gamePanel.inTheGame')}</h2>
                {doing && (
                    <span className="tnum font-mono text-[12px] text-faint">{elapsed(now.elapsed)}</span>
                )}
                <Badge color={state.color} dot>{state.label}</Badge>
            </div>

            {!playing ? (
                <>
                    <p className="text-[12px] leading-snug text-dim">
                        {t('gamePanel.shePlaysThroughBeacraftA')}
                    </p>
                    <ol className="mt-3 space-y-2.5">
                        <Step n={1} title={t('gamePanel.getTheMod')}>
                            {t('gamePanel.theNewestBeacraftForFabric')}
                        </Step>
                        <Step n={2} title={t('gamePanel.dropItInYourMods')}>
                            <Rich id="gamePanel.intoMinecraftModsWithThe" tags={{ code: (text) => <code className="font-mono text-[12px]">{text}</code> }} />
                        </Step>
                        <Step n={3} title={t('gamePanel.startMinecraftAndJoinA')}>
                            <Rich id="gamePanel.theModListensOnWs" tags={{ code: (text) => <code className="font-mono text-[12px]">{text}</code> }} />
                        </Step>
                        <Step n={4} title={t('gamePanel.turnMinecraftOnJustBelow')}>
                            {t('gamePanel.sheConnectsAndThisPanel')}
                        </Step>
                    </ol>
                    <div className="mt-4 flex flex-wrap gap-2">
                        <a
                            href={LINKS.modLatest}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex h-9 items-center gap-2 rounded-b2 bg-text px-4 text-[13px] font-semibold text-bg transition-opacity hover:opacity-90"
                        >
                            <Download size={14} /> {t('gamePanel.getBeacraftLatest')} <ArrowUpRight size={13} />
                        </a>
                        <a
                            href={docsPage('skills/minecraft#the-mod')}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex h-9 items-center gap-2 rounded-b2 px-3 text-[13px] font-semibold text-dim transition-colors hover:bg-fill-2 hover:text-text"
                        >
                            <BookOpen size={14} /> {t('gamePanel.installGuide')}
                        </a>
                        {gameConsole.available && (
                            <Button size="md" variant="ghost" onClick={gameConsole.open}>
                                <Terminal size={13} /> {t('gamePanel.openTheConsole')}
                            </Button>
                        )}
                    </div>
                </>
            ) : (
                <>
                    <p className="break-words text-[13px] leading-snug text-text">
                        {doing ? now.doing : t('gamePanel.herHandsAreFreeShe')}
                    </p>

                    {doing && now.progress && (
                        <p className="mt-2.5 border-l border-line pl-3 text-[12px] italic leading-snug text-dim">
                            {now.progress}
                        </p>
                    )}

                    {now.last && (
                        <p className="mt-2.5 break-words text-[12px] leading-snug text-faint">
                            {t('gamePanel.lastFinished', { last: now.last })}
                        </p>
                    )}

                    <div className="mt-4 flex flex-wrap gap-2">
                        {doing && (
                            <Button
                                size="md"
                                variant="danger"
                                loading={busy}
                                onClick={() => act(() => api.stopMinecraft(), t('gamePanel.sheDidNotStop'))}
                            >
                                <Square size={13} /> {t('common.stop')}
                            </Button>
                        )}
                        <Button
                            size="md"
                            variant="ghost"
                            onClick={() => act(() => api.askMinecraft(), t('gamePanel.sheDidNotAnswer'))}
                        >
                            <Hand size={13} /> {t('gamePanel.askHerWhatSheIs')}
                        </Button>
                        {gameConsole.available && (
                            <Button size="md" variant="ghost" onClick={gameConsole.open}>
                                <Terminal size={13} /> {t('gamePanel.console')}
                            </Button>
                        )}
                    </div>
                </>
            )}
        </Glass>
    );
}

function Step({ n, title, children }) {
    return (
        <li className="flex gap-3">
            <span className="grid h-5 w-5 shrink-0 place-items-center rounded-full border border-line font-mono text-[11px] text-dim">
                {n}
            </span>
            <span className="min-w-0">
                <span className="block text-[12px] font-semibold text-text">{title}</span>
                <span className="mt-0.5 block text-[12px] leading-snug text-faint">{children}</span>
            </span>
        </li>
    );
}
