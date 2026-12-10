import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowUpRight, BookOpen, Download, Hand, Square, Terminal } from 'lucide-react';
import { api } from '../../api';
import { docsPage, LINKS } from '../../lib/links';
import { useMinecraftConsole } from '../../state/ConsoleProvider';
import { Glass } from '../glass/Glass';
import { Button } from '../ui/controls';
import { Badge } from '../ui/feedback';
import { useToast } from '../../state/ToastProvider';

const POLL_MS = 2000;

// only three answers: busy, idle, or not there at all
const STATES = {
    busy: { label: 'playing', color: 'var(--flux-act)' },
    idle: { label: 'standing still', color: 'var(--text-dim)' },
    off: { label: 'not in the game', color: 'var(--text-dim)' },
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
    const [now, setNow] = useState(null);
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
                <h2 className="mr-auto font-display text-[13px] font-semibold text-text">In the game</h2>
                {doing && (
                    <span className="tnum font-mono text-[11px] text-faint">{elapsed(now.elapsed)}</span>
                )}
                <Badge color={state.color} dot>{state.label}</Badge>
            </div>

            {!playing ? (
                <>
                    <p className="text-[12px] leading-snug text-dim">
                        She plays through BeaCraft, a mod in your own Minecraft. Four steps and she is in:
                    </p>
                    <ol className="mt-3 space-y-2.5">
                        <Step n={1} title="Get the mod">
                            The newest BeaCraft for Fabric, NeoForge or Forge is at the top of its Modrinth page.
                            Pick the jar for your Minecraft version.
                        </Step>
                        <Step n={2} title="Drop it in your mods folder">
                            Into <code className="font-mono text-[11px]">.minecraft/mods/</code>, with the matching loader installed.
                        </Step>
                        <Step n={3} title="Start Minecraft and join a world">
                            The mod listens on <code className="font-mono text-[11px]">ws://127.0.0.1:8080</code>; the Agent URL below must match it.
                        </Step>
                        <Step n={4} title="Turn Minecraft on, just below">
                            She connects, and this panel shows what she is doing.
                        </Step>
                    </ol>
                    <div className="mt-4 flex flex-wrap gap-2">
                        <a
                            href={LINKS.modLatest}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex h-9 items-center gap-2 rounded-b2 bg-text px-4 text-[13px] font-semibold text-bg transition-opacity hover:opacity-90"
                        >
                            <Download size={14} /> Get BeaCraft (latest) <ArrowUpRight size={13} />
                        </a>
                        <a
                            href={docsPage('skills/minecraft#the-mod')}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex h-9 items-center gap-2 rounded-b2 px-3 text-[13px] font-semibold text-dim transition-colors hover:bg-fill-2 hover:text-text"
                        >
                            <BookOpen size={14} /> Install guide
                        </a>
                        {gameConsole.available && (
                            <Button size="md" variant="ghost" onClick={gameConsole.open}>
                                <Terminal size={13} /> Open the console
                            </Button>
                        )}
                    </div>
                </>
            ) : (
                <>
                    <p className="break-words text-[13px] leading-snug text-text">
                        {doing ? now.doing : 'Her hands are free. She decides what to do next.'}
                    </p>

                    {doing && now.progress && (
                        <p className="mt-2.5 border-l border-line pl-3 text-[12px] italic leading-snug text-dim">
                            {now.progress}
                        </p>
                    )}

                    {now.last && (
                        <p className="mt-2.5 break-words text-[12px] leading-snug text-faint">
                            Last finished: {now.last}
                        </p>
                    )}

                    <div className="mt-4 flex flex-wrap gap-2">
                        {doing && (
                            <Button
                                size="md"
                                variant="danger"
                                loading={busy}
                                onClick={() => act(() => api.stopMinecraft(), 'She did not stop')}
                            >
                                <Square size={13} /> Stop
                            </Button>
                        )}
                        <Button
                            size="md"
                            variant="ghost"
                            onClick={() => act(() => api.askMinecraft(), 'She did not answer')}
                        >
                            <Hand size={13} /> Ask her what she is doing
                        </Button>
                        {gameConsole.available && (
                            <Button size="md" variant="ghost" onClick={gameConsole.open}>
                                <Terminal size={13} /> Console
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
            <span className="grid h-5 w-5 shrink-0 place-items-center rounded-full border border-line font-mono text-[10px] text-dim">
                {n}
            </span>
            <span className="min-w-0">
                <span className="block text-[12px] font-semibold text-text">{title}</span>
                <span className="mt-0.5 block text-[11px] leading-snug text-faint">{children}</span>
            </span>
        </li>
    );
}
