import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
    ArrowRight, ArrowUpRight, BookOpen, CornerDownLeft, Download, Moon, Search, Settings, Square, Sun, Terminal,
} from 'lucide-react';
import { useLocation } from 'react-router-dom';
import { api } from '../api';
import { cn } from '../lib/cn';
import { NAV, SETTINGS_SECTIONS } from '../lib/nav';
import { LINKS } from '../lib/links';
import { whereAmI } from '../lib/wayfinding';
import { useMinecraftConsole } from '../state/ConsoleProvider';
import { useBrain } from '../state/BrainProvider';
import { useAppearance } from '../state/AppearanceProvider';
import { useToast } from '../state/ToastProvider';
import { Modal } from './ui/Modal';
import { t } from '../i18n/index.js';
import { useLanguage } from '../i18n/useLanguage';

export function CommandPalette({ open, onClose }) {
    const [query, setQuery] = useState('');
    const [cursor, setCursor] = useState(0);
    const listRef = useRef(null);

    const navigate = useNavigate();
    const toast = useToast();
    const { isSleeping, isSpeaking, interrupt, toggleSleep, refreshOverview } = useBrain();
    const { toggleTheme, settings } = useAppearance();
    const gameConsole = useMinecraftConsole();
    const location = useLocation();

    const language = useLanguage();
    const commands = useMemo(() => {
        const go = (to) => () => navigate(to);
        const items = NAV.map((item) => ({
            id: item.to,
            label: item.label,
            hint: item.hint,
            group: t('commandPalette.goTo'),
            icon: item.icon,
            run: go(item.to),
        }));

        items.push({
            id: 'settings',
            label: t('common.settings'),
            hint: t('commandPalette.everySectionWithASearch'),
            group: t('commandPalette.goTo'),
            icon: Settings,
            run: go('/dashboard/settings'),
        });

        for (const section of SETTINGS_SECTIONS) {
            items.push({
                id: `settings-${section.id}`,
                label: t('commandPalette.settings', { label: section.label }),
                hint: section.hint,
                keywords: section.keywords,
                group: t('commandPalette.goTo'),
                icon: section.icon,
                run: go(`/dashboard/settings/${section.id}`),
            });
        }

        const open = (url) => () => window.open(url, '_blank', 'noopener');
        const here = whereAmI(location.pathname);
        // what goes with this screen comes first: it is what somebody here looks for next
        const related = here.related.map((link) => ({
            id: `related-${link.to || link.href}`,
            label: link.label,
            hint: link.href ? t('commandPalette.opensInANewTab') : t('commandPalette.goesWith', { label: here.here.label }),
            group: t('commandPalette.goesWithThisPage'),
            icon: link.href ? ArrowUpRight : ArrowRight,
            run: link.href ? open(link.href) : go(link.to),
        }));
        items.unshift(...related);
        items.push(
            {
                id: 'docs-here',
                label: t('commandPalette.docsFor', { label: here.here.label }),
                hint: t('commandPalette.howThisScreenWorks'),
                group: t('commandPalette.help'),
                icon: BookOpen,
                run: open(here.docs),
            },
            {
                id: 'docs',
                label: t('commandPalette.allTheDocs'),
                hint: t('commandPalette.setupEveryAbilityAndEvery'),
                keywords: 'help guide manual documentation',
                group: t('commandPalette.help'),
                icon: BookOpen,
                run: open(LINKS.docs),
            },
            {
                id: 'mod',
                label: t('commandPalette.getTheMinecraftModLatest'),
                hint: t('commandPalette.beacraftOnModrinth'),
                keywords: 'beacraft modrinth download jar fabric neoforge forge',
                group: t('commandPalette.help'),
                icon: Download,
                run: open(LINKS.modLatest),
            },
        );
        if (gameConsole.available) {
            items.push({
                id: 'console',
                label: t('commandPalette.openTheMinecraftConsole'),
                hint: t('commandPalette.driveHerBodyInThe'),
                keywords: 'minecraft game debug control',
                group: t('commandPalette.do'),
                icon: Terminal,
                run: gameConsole.open,
            });
        }

        items.push(
            {
                id: 'new-chat',
                label: t('commandPalette.startANewConversation'),
                hint: t('commandPalette.closesTheCurrentOneAnd'),
                group: t('commandPalette.do'),
                run: async () => {
                    await api.createSession();
                    await refreshOverview();
                    navigate('/dashboard/companion');
                    toast.success(t('commandPalette.newConversationStarted'));
                },
            },
            {
                id: 'sleep',
                label: isSleeping ? t('common.wakeHerUp') : t('commandPalette.putHerToSleep'),
                hint: isSleeping ? t('commandPalette.backToTheLiveLoop') : t('commandPalette.runsADreamPassOver'),
                group: t('commandPalette.do'),
                icon: isSleeping ? Sun : Moon,
                run: toggleSleep,
            },
            {
                id: 'theme',
                label: settings.theme === 'dark' ? t('commandPalette.switchToTheLightTheme') : t('commandPalette.switchToTheDarkTheme'),
                group: t('commandPalette.do'),
                icon: settings.theme === 'dark' ? Sun : Moon,
                run: toggleTheme,
            },
            {
                id: 'save-memory',
                label: t('commandPalette.saveThisConversationToMemory'),
                hint: t('commandPalette.doesNotWaitForThe'),
                group: t('commandPalette.do'),
                run: async () => {
                    const result = await api.saveMemory();
                    if (result.status === 'success') toast.success(t('commandPalette.savedToLongTermMemory'));
                    else toast.error(t('common.nothingWasSaved'), result.message);
                },
            },
        );

        if (isSpeaking) {
            items.unshift({
                id: 'interrupt',
                label: t('commandPalette.stopHerTalking'),
                hint: t('commandPalette.cutsTheAudioAndThe'),
                group: t('commandPalette.do'),
                icon: Square,
                run: interrupt,
            });
        }

        return items;
    }, [navigate, location.pathname, gameConsole, isSleeping, isSpeaking, interrupt, toggleSleep, toggleTheme, settings.theme, toast, refreshOverview, language]);

    const results = useMemo(() => {
        const needle = query.trim().toLowerCase();
        const matched = needle
            ? commands.filter((c) =>
                [c.label, c.hint, c.keywords].join(' ').toLowerCase().includes(needle))
            : commands;
        // the group heading belongs to the data, not to a variable mutated while rendering
        return matched.map((command, index, all) => ({
            ...command,
            startsGroup: index === 0 || all[index - 1].group !== command.group,
        }));
    }, [commands, query]);

    useEffect(() => { setCursor(0); }, [query, open]);
    useEffect(() => { if (open) setQuery(''); }, [open]);

    const runAt = async (index) => {
        const command = results[index];
        if (!command) return;
        onClose();
        try {
            await command.run();
        } catch (e) {
            toast.error(t('commandPalette.thatCommandFailed'), e.message);
        }
    };

    const onKeyDown = (event) => {
        if (event.key === 'ArrowDown') {
            event.preventDefault();
            setCursor((c) => Math.min(c + 1, results.length - 1));
        } else if (event.key === 'ArrowUp') {
            event.preventDefault();
            setCursor((c) => Math.max(c - 1, 0));
        } else if (event.key === 'Enter') {
            event.preventDefault();
            runAt(cursor);
        }
    };

    useEffect(() => {
        listRef.current?.querySelector('[data-active="true"]')?.scrollIntoView({ block: 'nearest' });
    }, [cursor]);

    return (
        <Modal open={open} onClose={onClose} size="md">
            <div className="-mx-5 -my-4">
                <div className="flex items-center gap-3 border-b border-line px-4 py-3">
                    <Search size={16} className="shrink-0 text-faint" />
                    <input
                        autoFocus
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                        onKeyDown={onKeyDown}
                        placeholder={t('commandPalette.whereToOrWhatShould')}
                        aria-label={t('commandPalette.searchCommands')}
                        className="bare w-full bg-transparent text-sm text-text outline-none placeholder:text-faint"
                    />
                    <button
                        type="button"
                        onClick={onClose}
                        aria-label={t('common.close')}
                        className="shrink-0 rounded border border-line px-1.5 py-0.5 font-mono text-[10px] text-faint transition-colors hover:border-line-strong hover:text-text"
                    >
                        esc
                    </button>
                </div>

                <div ref={listRef} className="max-h-[52vh] overflow-y-auto p-2">
                    {results.length === 0 && (
                        <p className="px-3 py-6 text-center text-[13px] text-faint">
                            {t('commandPalette.nothingMatches', { query })}
                        </p>
                    )}
                    {results.map((command, index) => {
                        const active = index === cursor;
                        const Icon = command.icon;
                        return (
                            <React.Fragment key={command.id}>
                                {command.startsGroup && (
                                    <p className="px-3 pb-1 pt-3 text-[10px] font-semibold uppercase tracking-widest text-faint">
                                        {command.group}
                                    </p>
                                )}
                                <button
                                    data-active={active}
                                    onMouseEnter={() => setCursor(index)}
                                    onClick={() => runAt(index)}
                                    className={cn(
                                        'flex w-full items-center gap-3 rounded-b2 px-3 py-2 text-left transition-colors',
                                        active ? 'bg-fill-3 text-text' : 'text-dim hover:text-text',
                                    )}
                                >
                                    {Icon ? <Icon size={15} className="shrink-0 text-faint" /> : <span className="w-[15px]" />}
                                    <span className="min-w-0 flex-1">
                                        <span className="block truncate text-[13px] font-medium">{command.label}</span>
                                        {command.hint && (
                                            <span className="block truncate text-[11px] text-faint">{command.hint}</span>
                                        )}
                                    </span>
                                    {active && <CornerDownLeft size={13} className="shrink-0 text-faint" />}
                                </button>
                            </React.Fragment>
                        );
                    })}
                </div>
            </div>
        </Modal>
    );
}
