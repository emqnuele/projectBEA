import React, { useCallback, useEffect, useState, useSyncExternalStore } from 'react';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import { AnimatePresence, motion } from 'framer-motion';
import {
    BookOpen, Check, ChevronDown, ChevronLeft, LogOut, MessageSquarePlus, PanelLeft, Pencil, Power, Search, Settings, Trash2, X,
} from 'lucide-react';
import { api, last, warm } from '../api';
import { comingTo } from '../pages';
import { cn } from '../lib/cn';
import { NAV } from '../lib/nav';
import { AUTHOR, LINKS, pretty } from '../lib/links';
import { relativeTime } from '../lib/format';
import { groupByDay } from '../lib/days';
import { draft } from '../lib/draft';
import { DESKTOP, useMediaQuery } from '../hooks/useMediaQuery';
import { useToast } from '../state/ToastProvider';
import { useDialog } from '../state/DialogProvider';
import { useAuth } from '../state/AuthProvider';
import { useBrain } from '../state/BrainProvider';
import { usePower } from '../state/power';
import { Glass } from './glass/Glass';
import { IconButton } from './ui/controls';
import { Spinner } from './ui/feedback';
import { SNAP } from '../lib/springs';
import { t } from '../i18n/index.js';
import { said } from '../i18n/engine.js';

const COLLAPSE_KEY = 'bea.sidebar.collapsed';
const BEHIND_KEY = 'bea.sidebar.behind';
const FIRST_BEHIND = NAV.find((item) => item.behind)?.to;
// on a small laptop the whole menu leaves no room for the conversations
const ROOMY = '(min-height: 760px)';
// below this the whole list is in view and a search box is only in the way
const SEARCH_FROM = 7;

export function Sidebar({ mobileOpen, onCloseMobile }) {
    const [collapsedPreference, setCollapsedPreference] = useState(
        () => localStorage.getItem(COLLAPSE_KEY) === '1',
    );
    const [behindPreference, setBehindPreference] = useState(() => localStorage.getItem(BEHIND_KEY));
    const [sessions, setSessions] = useState(() => last(() => api.sessions()) ?? null);
    const [renaming, setRenaming] = useState(null);
    const [draftTitle, setDraftTitle] = useState('');
    const [search, setSearch] = useState('');
    const unsaved = useSyncExternalStore(draft.subscribe, draft.pending);

    const navigate = useNavigate();
    const toast = useToast();
    const dialog = useDialog();
    const { required, exposed, hasPassword, signOut } = useAuth();
    const { canTurnOff, turnOff } = usePower();
    const isDesktop = useMediaQuery(DESKTOP);
    const roomy = useMediaQuery(ROOMY);
    const { pathname } = useLocation();
    // the page somebody is on is never folded away
    const behindOpen = NAV.some((item) => item.behind && (item.end ? pathname === item.to : pathname.startsWith(item.to)))
        || (behindPreference ? behindPreference === 'open' : roomy);
    const foldBehind = (open) => {
        localStorage.setItem(BEHIND_KEY, open ? 'open' : 'folded');
        setBehindPreference(open ? 'open' : 'folded');
    };
    const { status, overview, refreshOverview, name } = useBrain();
    const activeSession = status?.session_id;

    // the rail only narrows on desktop: on a phone this is a drawer that slides
    // over the page, and a 74px drawer would be a worse version of the menu
    const rail = collapsedPreference && isDesktop;

    useEffect(() => {
        localStorage.setItem(COLLAPSE_KEY, collapsedPreference ? '1' : '0');
    }, [collapsedPreference]);

    useEffect(() => {
        if (!mobileOpen) return undefined;
        const onKeyDown = (event) => { if (event.key === 'Escape') onCloseMobile?.(); };
        window.addEventListener('keydown', onKeyDown);
        return () => window.removeEventListener('keydown', onKeyDown);
    }, [mobileOpen, onCloseMobile]);

    const loadSessions = useCallback(async () => {
        try {
            setSessions(await api.sessions());
        } catch {
            setSessions((was) => was ?? []);
        }
    }, []);

    // the list carries each count and title, so it is read again as the open one grows
    const said = overview?.session?.message_count;
    const title = overview?.session?.title;
    useEffect(() => { loadSessions(); }, [loadSessions, activeSession, said, title]);

    const startNewChat = async () => {
        const ok = await dialog.confirm({
            title: t('sidebar.startANewConversation'),
            message: t('sidebar.theCurrentOneIsSaved'),
            confirmLabel: t('sidebar.startNew'),
        });
        if (!ok) return;
        try {
            await api.createSession();
            await loadSessions();
            await refreshOverview();
            navigate('/dashboard/companion');
            toast.success(t('sidebar.newConversationStarted'));
        } catch (e) {
            toast.error(t('sidebar.couldNotStartAConversation'), e.message);
        }
    };

    // the open one is talked in on the companion screen, the others are only read
    const needle = search.trim().toLowerCase();
    // every start opens one, and one nobody spoke in is not a conversation
    const spoken = (sessions || []).filter((session) => session.message_count > 0 || session.id === activeSession);
    const found = spoken.filter((session) => !needle
        || `${sessionLabel(session)} ${session.preview || ''}`.toLowerCase().includes(needle));
    const days = groupByDay(found, (session) => session.timestamp);

    const openSession = (id) => {
        navigate(id === activeSession ? '/dashboard/companion' : `/dashboard/conversations/${id}`);
        onCloseMobile?.();
    };

    const saveTitle = async (id) => {
        const title = draftTitle.trim();
        setRenaming(null);
        if (!title) return;
        try {
            await api.renameSession(id, title);
            await loadSessions();
        } catch (e) {
            toast.error(t('sidebar.couldNotRenameIt'), e.message);
        }
    };

    const leave = async () => {
        try {
            await signOut();
        } catch (e) {
            toast.error(t('sidebar.youAreStillSignedIn'), e.message);
        }
    };

    const removeSession = async (session) => {
        const ok = await dialog.confirm({
            title: t('sidebar.delete', { session: sessionLabel(session) }),
            message: t('sidebar.theTranscriptIsRemovedFrom'),
            confirmLabel: t('sidebar.delete2'),
            danger: true,
        });
        if (!ok) return;
        try {
            await api.deleteSession(session.id);
            await loadSessions();
            toast.success(t('sidebar.conversationDeleted'));
        } catch (e) {
            toast.error(t('sidebar.couldNotDeleteIt'), e.message);
        }
    };

    return (
        <>
            <AnimatePresence>
                {mobileOpen && (
                    <motion.div
                        initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
                        onClick={onCloseMobile}
                        className="fixed inset-0 z-40 bg-black/50 backdrop-blur-[2px] lg:hidden"
                    />
                )}
            </AnimatePresence>

            <Glass
                as="nav"
                aria-label={t('sidebar.sections')}
                // a closed drawer is off the screen, not gone: the keyboard must not walk through it
                inert={!isDesktop && !mobileOpen}
                className={cn(
                    'glass-drawer fixed inset-y-0 left-0 z-50 flex w-[min(18rem,85vw)] flex-col overflow-hidden rounded-none border-y-0 border-l-0 p-3',
                    'max-lg:pt-[max(0.75rem,env(safe-area-inset-top))] max-lg:pb-[max(0.75rem,env(safe-area-inset-bottom))] max-lg:pl-[max(0.75rem,env(safe-area-inset-left))]',
                    'transition-transform duration-[420ms] ease-[cubic-bezier(0.32,0.72,0,1)] lg:static lg:z-auto lg:h-full lg:rounded-b4 lg:border',
                    'lg:translate-x-0 lg:transition-[width] lg:duration-300',
                    rail ? 'lg:w-[76px]' : 'lg:w-[248px]',
                    mobileOpen ? 'translate-x-0' : '-translate-x-full',
                )}
            >
                <header
                    className={cn(
                        'mb-3 flex shrink-0 items-center pt-0.5',
                        rail ? 'justify-center' : 'gap-2 px-1',
                    )}
                >
                    <BrandMark rail={rail} name={name} />
                    {!rail && (
                        <IconButton
                            label={t('sidebar.collapseTheSidebar')}
                            size="sm"
                            onClick={() => setCollapsedPreference(true)}
                            className="ml-auto max-lg:hidden"
                        >
                            <ChevronLeft size={14} />
                        </IconButton>
                    )}
                    <IconButton label={t('sidebar.closeTheMenu')} size="sm" onClick={onCloseMobile} className="ml-auto lg:hidden">
                        <X size={15} />
                    </IconButton>
                </header>

                {/* The way to every screen comes first: with little height the menu scrolls,
                    and on a phone on its side what is under it scrolls along. */}
                <div className="flex min-h-0 flex-1 flex-col short:overflow-y-auto">
                <div className="flex min-h-0 flex-1 flex-col overflow-y-auto short:flex-none short:overflow-visible">
                <ul className="shrink-0 space-y-0.5">
                    {NAV.filter((item) => rail || behindOpen || !item.behind || item.to === FIRST_BEHIND).map((item) => (
                        <li key={item.to}>
                            {item.to === FIRST_BEHIND && (
                                rail
                                    ? <span aria-hidden="true" className="mx-3 my-2 block h-px bg-line" />
                                    : (
                                        <button
                                            type="button"
                                            aria-expanded={behindOpen}
                                            onClick={() => foldBehind(!behindOpen)}
                                            className="flex w-full items-center gap-1.5 px-2.5 pb-1 pt-3 text-left text-[12px] font-semibold text-faint hover:text-text"
                                        >
                                            {t('sidebar.behindTheScenes')}
                                            <ChevronDown size={12} className={cn('transition-transform', !behindOpen && '-rotate-90')} />
                                        </button>
                                    )
                            )}
                            {(rail || behindOpen || !item.behind) && <NavLink
                                to={item.to}
                                end={item.end}
                                onClick={onCloseMobile}
                                onPointerEnter={() => comingTo(item.to)}
                                onPointerDown={() => comingTo(item.to)}
                                onFocus={() => comingTo(item.to)}
                                title={rail ? `${item.label}: ${item.hint}` : item.hint}
                                className={({ isActive }) => cn(
                                    'group relative flex items-center rounded-b2 py-2 pointer-coarse:py-2.5 text-[13px] font-medium transition-[color,background-color,transform] duration-150 ease-out active:scale-[0.985] active:duration-75',
                                    rail ? 'justify-center px-0' : 'gap-3 px-2.5',
                                    isActive ? 'text-text' : 'text-dim hover:bg-fill-2 hover:text-text',
                                )}
                            >
                                {({ isActive }) => (
                                    <>
                                        {isActive && (
                                            <motion.span
                                                layoutId="nav-active"
                                                transition={SNAP}
                                                className="absolute inset-0 rounded-b2 border border-line bg-fill-3 shadow-[inset_0_1px_0_rgb(255_255_255/calc(0.07*var(--lg-light)))]"
                                            />
                                        )}
                                        {/* the pill says where you are: a dot beside it said it twice */}
                                        <span className="relative shrink-0"><item.icon size={17} strokeWidth={isActive ? 2.1 : 1.8} /></span>
                                        {!rail && <span className="relative truncate">{item.label}</span>}
                                    </>
                                )}
                            </NavLink>}
                        </li>
                    ))}
                </ul>

                <div className={cn('mt-4 flex min-h-0 shrink-0 flex-col', !rail && 'grow basis-36')}>
                    <div className={cn('mb-2 flex shrink-0 items-center', rail ? 'justify-center' : 'gap-2 px-2.5')}>
                        {!rail && (
                            <span className="eyebrow text-faint" title={t('sidebar.savedTranscriptsTheCompanion')}>
                                {t('sidebar.conversations')}
                            </span>
                        )}
                        <IconButton
                            label={t('common.newConversation')}
                            size="sm"
                            onClick={startNewChat}
                            className={cn(!rail && 'ml-auto')}
                        >
                            <MessageSquarePlus size={15} />
                        </IconButton>
                    </div>

                    {!rail && (
                        <div className="min-h-0 flex-1 space-y-0.5 overflow-y-auto pb-2 pr-0.5">
                            {sessions === null && (
                                <div className="flex justify-center py-4"><Spinner /></div>
                            )}
                            {sessions?.length === 0 && (
                                <p className="px-2.5 py-2 text-[12px] leading-snug text-faint">
                                    {t('sidebar.nothingYetSaySomethingTo')}
                                </p>
                            )}
                            {sessions?.length >= SEARCH_FROM && (
                                <label className="relative mb-1 block">
                                    <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-faint" />
                                    <input
                                        type="search"
                                        value={search}
                                        onChange={(e) => setSearch(e.target.value)}
                                        onKeyDown={(e) => e.key === 'Escape' && setSearch('')}
                                        placeholder={t('sidebar.findAConversation')}
                                        aria-label={t('sidebar.findAConversation')}
                                        className="w-full rounded-b1 border border-line bg-fill py-1 pl-7 pr-2 text-[12px] text-text outline-none placeholder:text-faint"
                                    />
                                </label>
                            )}
                            {needle && found.length === 0 && (
                                <p className="px-2.5 py-2 text-[12px] text-faint">{t('sidebar.noConversationByThatName')}</p>
                            )}
                            {days.map((day) => (
                                <React.Fragment key={`${day.label}:${day.items[0].id}`}>
                                <p className="px-2.5 pb-0.5 pt-2 eyebrow text-faint">{day.label}</p>
                                {day.items.map((session) => {
                                const isActive = session.id === activeSession;
                                if (renaming === session.id) {
                                    return (
                                        <div key={session.id} className="flex items-center gap-1 px-1 py-1">
                                            <input
                                                autoFocus
                                                value={draftTitle}
                                                onChange={(e) => setDraftTitle(e.target.value)}
                                                onKeyDown={(e) => {
                                                    if (e.key === 'Enter') saveTitle(session.id);
                                                    if (e.key === 'Escape') setRenaming(null);
                                                }}
                                                aria-label={t('sidebar.conversationName')}
                                                className="min-w-0 flex-1 rounded-b1 border border-line-strong bg-fill-2 px-2 py-1 text-xs text-text outline-none"
                                            />
                                            <IconButton label={t('sidebar.saveTheName')} size="sm" onClick={() => saveTitle(session.id)}>
                                                <Check size={13} />
                                            </IconButton>
                                        </div>
                                    );
                                }
                                return (
                                    <div
                                        key={session.id}
                                        className={cn(
                                            'group flex items-center gap-1 rounded-b2 px-1 transition-colors',
                                            isActive
                                                ? 'border border-line bg-fill-3'
                                                : 'border border-transparent hover:bg-fill',
                                        )}
                                    >
                                        <button
                                            onClick={() => openSession(session.id)}
                                            onPointerEnter={() => { if (!isActive) warm(() => api.sessionMessages(session.id)); }}
                                            title={t('sidebar.open', { session: sessionLabel(session) })}
                                            className="min-w-0 flex-1 px-1.5 py-1.5 text-left"
                                        >
                                            <span className={cn('block truncate text-xs font-medium', isActive ? 'text-text' : 'text-dim')}>
                                                {sessionLabel(session)}
                                            </span>
                                            <span className="block truncate text-[11px] text-faint">
                                                {relativeTime(session.timestamp)} · {t('sidebar.messages', { count: session.message_count })}
                                            </span>
                                        </button>
                                        <span className="flex shrink-0 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100">
                                            <IconButton
                                                label={t('sidebar.rename')}
                                                size="sm"
                                                onClick={() => { setRenaming(session.id); setDraftTitle(sessionLabel(session)); }}
                                            >
                                                <Pencil size={12} />
                                            </IconButton>
                                            {!isActive && (
                                                <IconButton label={t('sidebar.delete2')} size="sm" onClick={() => removeSession(session)}>
                                                    <Trash2 size={12} />
                                                </IconButton>
                                            )}
                                        </span>
                                    </div>
                                );
                            })}
                                </React.Fragment>
                            ))}
                        </div>
                    )}
                </div>

                </div>

                <div className="mt-2 shrink-0 border-t border-line pt-2">
                    {rail && (
                        <div className="mb-1 flex justify-center">
                            <IconButton
                                label={t('sidebar.expandTheSidebar')}
                                onClick={() => setCollapsedPreference(false)}
                            >
                                <PanelLeft size={17} />
                            </IconButton>
                        </div>
                    )}
                    <NavLink
                        to="/dashboard/settings"
                        onClick={onCloseMobile}
                        title={unsaved ? t('sidebar.settingsChangesNotSavedYet') : (rail ? t('common.settings') : undefined)}
                        className={({ isActive }) => cn(
                            'flex items-center rounded-b2 py-2 pointer-coarse:py-2.5 text-[13px] font-medium transition-colors',
                            rail ? 'justify-center px-0' : 'gap-3 px-2.5',
                            isActive ? 'bg-fill-3 text-text' : 'text-dim hover:bg-fill-2 hover:text-text',
                        )}
                    >
                        <Settings size={17} className="shrink-0" />
                        {!rail && <span>{t('common.settings')}</span>}
                        {unsaved && (
                            <span className={cn('h-1.5 w-1.5 shrink-0 rounded-full', !rail && 'ml-auto')} style={{ background: 'var(--vital)' }}>
                                <span className="sr-only">{t('sidebar.changesNotSavedYet')}</span>
                            </span>
                        )}
                    </NavLink>
                    <a
                        href={LINKS.docs}
                        target="_blank"
                        rel="noreferrer"
                        title={rail ? t('sidebar.docsAndGuides') : t('sidebar.setupGuidesAndHowEverything')}
                        className={cn(
                            'flex items-center rounded-b2 py-2 pointer-coarse:py-2.5 text-[13px] font-medium text-dim transition-colors hover:bg-fill-2 hover:text-text',
                            rail ? 'justify-center px-0' : 'gap-3 px-2.5',
                        )}
                    >
                        <BookOpen size={17} className="shrink-0" />
                        {!rail && <span>{t('sidebar.docsAndGuides')}</span>}
                    </a>
                    {canTurnOff && !exposed && (
                        <button
                            type="button"
                            onClick={turnOff}
                            title={rail ? t('sidebar.turnHerOff') : undefined}
                            aria-label={t('sidebar.turnHerOff')}
                            className={cn(
                                'flex w-full items-center rounded-b2 py-2 pointer-coarse:py-2.5 text-[13px] font-medium text-dim transition-colors hover:bg-fill-2 hover:text-text',
                                rail ? 'justify-center px-0' : 'gap-3 px-2.5',
                            )}
                        >
                            <Power size={17} className="shrink-0" />
                            {!rail && <span>{t('sidebar.turnHerOff')}</span>}
                        </button>
                    )}
                    {/* with no password, signing out would only lock her owner out */}
                    {required && hasPassword && (
                        <button
                            type="button"
                            onClick={leave}
                            title={rail ? t('sidebar.signOut') : undefined}
                            aria-label={t('sidebar.signOut')}
                            className={cn(
                                'flex w-full items-center rounded-b2 py-2 pointer-coarse:py-2.5 text-[13px] font-medium text-dim transition-colors hover:bg-fill-2 hover:text-text',
                                rail ? 'justify-center px-0' : 'gap-3 px-2.5',
                            )}
                        >
                            <LogOut size={17} className="shrink-0" />
                            {!rail && <span>{t('sidebar.signOut')}</span>}
                        </button>
                    )}
                    {!rail && (
                        <>
                            <p className="truncate px-2.5 pt-2 text-[11px] tracking-wider text-faint">
                                {t('sidebar.controlRoom', { name })}{status?.version ? ` · v${status.version}` : ''}
                            </p>
                            <ProjectLinks />
                        </>
                    )}
                </div>
                </div>
            </Glass>
        </>
    );
}

/**
 * Whose project this is, and where the rest of it is written down.
 *
 * At the bottom of the rail, under the version, because it is the one thing
 * here that is not about running her — and because the docs are the answer to
 * most of the questions this screen raises.
 */
function ProjectLinks() {
    // "Docs and guides" sits right above, so the docs are not listed again here;
    // two links with no separator, which would be left hanging when they wrap
    const links = [
        { href: LINKS.site, label: pretty(LINKS.site) },
        { href: LINKS.author, label: t('sidebar.by', { author: AUTHOR }) },
    ];
    return (
        <p className="flex flex-wrap items-center gap-x-3 px-2.5 pt-1 text-[11px] text-faint">
            {links.map((link) => (
                <a
                    key={link.href}
                    href={link.href}
                    target="_blank"
                    rel="noreferrer"
                    className="truncate transition-colors hover:text-dim"
                >
                    {link.label}
                </a>
            ))}
        </p>
    );
}

function sessionLabel(session) {
    return session.title?.trim() || said(session.preview?.replace(/\.\.\.$/, '')) || t('sidebar.untitled');
}

function BrandMark({ rail, name }) {
    return (
        <div className={cn('flex min-w-0 items-center', rail ? 'justify-center' : 'gap-2.5')}>
            <img
                src="/bea.ico"
                alt=""
                width={32}
                height={32}
                className="h-8 w-8 shrink-0 rounded-b2 border border-line object-cover"
            />
            {!rail && (
                <span className="min-w-0">
                    <span className="block truncate font-display text-[13px] font-bold leading-none text-text">{name}</span>
                    <span className="mt-1 block truncate eyebrow text-faint">{t('sidebar.controlRoom2')}</span>
                </span>
            )}
        </div>
    );
}
