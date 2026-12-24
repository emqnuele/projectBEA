import React, { Suspense, useEffect, useState } from 'react';
import { Outlet, useLocation } from 'react-router-dom';
import { AnimatePresence, motion } from 'framer-motion';
import { WifiOff } from 'lucide-react';
import { Sidebar } from '../components/Sidebar';
import { usePresence } from '../components/TopBar';
import { pageTitle } from '../lib/title';
import { whereAmI } from '../lib/wayfinding';
import { TopBar } from '../components/TopBar';
import { PayoutBanner } from '../components/director/PayoutBanner';
import { DreamWatcher } from '../components/dreams/DreamWatcher';
import { CommandPalette } from '../components/CommandPalette';
import { useBrain } from '../state/BrainProvider';
import { ConsoleProvider } from '../state/ConsoleProvider';
import { cn } from '../lib/cn';
import { Skeleton } from '../components/ui/feedback';

export default function AppShell() {
    const [menuOpen, setMenuOpen] = useState(false);
    const [paletteOpen, setPaletteOpen] = useState(false);
    const location = useLocation();
    const { connection, name } = useBrain();
    const presence = usePresence();

    // the page transition is keyed by the section, not the full path: moving
    // between settings sections must not tear down and refetch the page
    const sectionKey = location.pathname.split('/')[2] || 'overview';

    useEffect(() => {
        const onKeyDown = (event) => {
            if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
                event.preventDefault();
                setPaletteOpen((open) => !open);
            }
        };
        window.addEventListener('keydown', onKeyDown);
        return () => window.removeEventListener('keydown', onKeyDown);
    }, []);

    useEffect(() => { setMenuOpen(false); }, [location.pathname]);

    // several tabs or none in view: the title says which page and what she is up to
    const page = whereAmI(location.pathname).here.label;
    useEffect(() => {
        document.title = pageTitle(page, presence.key, name, connection === 'offline');
    }, [page, presence.key, name, connection]);

    return (
        <ConsoleProvider>
        <div
            className={cn(
                'flex h-full w-full gap-2.5 sm:gap-3',
                // clear of the notch and the home bar on a phone held either way
                'pt-[max(0.625rem,env(safe-area-inset-top))] pb-[max(0.625rem,env(safe-area-inset-bottom))]',
                'pl-[max(0.625rem,env(safe-area-inset-left))] pr-[max(0.625rem,env(safe-area-inset-right))]',
            )}
        >
            <Sidebar mobileOpen={menuOpen} onCloseMobile={() => setMenuOpen(false)} />

            <div className="flex min-w-0 flex-1 flex-col gap-2.5 sm:gap-3">
                <TopBar onOpenMenu={() => setMenuOpen(true)} onOpenPalette={() => setPaletteOpen(true)} />

                <AnimatePresence>
                    {connection === 'offline' && (
                        <motion.div
                            initial={{ opacity: 0, height: 0 }}
                            animate={{ opacity: 1, height: 'auto' }}
                            exit={{ opacity: 0, height: 0 }}
                            role="alert"
                            className="flex items-center gap-2.5 overflow-hidden rounded-b2 border px-3.5 py-2.5 text-[13px]"
                            style={{
                                color: 'var(--flux-err)',
                                borderColor: 'color-mix(in srgb, var(--flux-err) 34%, transparent)',
                                background: 'color-mix(in srgb, var(--flux-err) 10%, transparent)',
                            }}
                        >
                            <WifiOff size={15} className="shrink-0" />
                            <span>
                                The brain stopped answering. Everything on screen is the last thing it said —
                                start it with <code className="font-mono">uv run bea --web</code> and this clears itself.
                            </span>
                        </motion.div>
                    )}
                </AnimatePresence>

                <PayoutBanner />

                <main className="relative min-h-0 flex-1">
                    <AnimatePresence mode="wait">
                        <motion.div
                            key={sectionKey}
                            // Slide, never fade: this wrapper holds every pane on the
                            // page, and fading it would leave all of them clear (no
                            // frost behind them) until the fade was over.
                            initial={{ y: 8 }}
                            animate={{ y: 0, transition: { duration: 0.26, ease: [0.16, 1, 0.3, 1] } }}
                            exit={{ opacity: 0, transition: { duration: 0 } }}
                            className="h-full"
                        >
                            {/* a page is its own chunk: show its shape while it arrives */}
                            <Suspense fallback={<PageLoading />}>
                                <Outlet />
                            </Suspense>
                        </motion.div>
                    </AnimatePresence>
                </main>
            </div>

            <DreamWatcher />
            <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />
        </div>
        </ConsoleProvider>
    );
}

function PageLoading() {
    return (
        <div className="grid h-full auto-rows-min grid-cols-1 gap-2.5 md:grid-cols-6 xl:grid-cols-12" aria-busy="true">
            <Skeleton className="h-48 md:col-span-6 xl:col-span-5 xl:row-span-2 xl:h-auto" />
            <Skeleton className="h-28 md:col-span-3 xl:col-span-7" />
            <Skeleton className="h-28 md:col-span-3 xl:col-span-7" />
        </div>
    );
}
