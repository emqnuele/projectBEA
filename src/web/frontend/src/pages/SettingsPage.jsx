import React, { useCallback, useEffect, useEffectEvent, useMemo, useRef, useState } from 'react';
import { Link, NavLink, useNavigate, useParams } from 'react-router-dom';
import { AnimatePresence } from 'framer-motion';
import {
    ArrowLeft, ArrowRight, ArrowUpRight, BookOpen, CornerDownLeft, RotateCcw, Save, Search, X,
} from 'lucide-react';
import { api, last } from '../api';
import { applyChanges, changes, draft, onSaveKey } from '../lib/draft';
import { cn } from '../lib/cn';
import { SETTINGS_GROUPS, SETTINGS_SECTIONS } from '../lib/nav';
import { docsPage, LINKS } from '../lib/links';
import { neighbours, searchSettings } from '../lib/wayfinding';
import { useToast } from '../state/ToastProvider';
import { useBrain } from '../state/BrainProvider';
import { Glass, MotionGlass } from '../components/glass/Glass';
import { Button } from '../components/ui/controls';
import { Skeleton } from '../components/ui/feedback';
import { Select } from '../components/ui/fields';
import { SECTIONS } from './settings/sections';
import { AccessSection } from './settings/AccessSection';
import { AppearanceSection } from './settings/AppearanceSection';
import { SURFACE } from '../lib/springs';
import { chooseLanguage, t } from '../i18n/index.js';
import { said } from '../i18n/engine.js';
import { Rich } from '../i18n/Rich';

/**
 * One page, one config object, one save.
 *
 * The old version remounted itself on every category change and silently threw
 * away whatever you had typed. Sections are routes now, but the state lives
 * above them, so moving between sections keeps your edits and the save bar
 * follows you until you commit them.
 */
export default function SettingsPage() {
    const { section = null } = useParams();
    const [filter, setFilter] = useState('');
    const navigate = useNavigate();
    const [config, setConfig] = useState(() => {
        const data = last(() => api.config());
        return data ? applyChanges(data, draft.read()) : null;
    });
    const [saved, setSaved] = useState(() => {
        const data = last(() => api.config());
        return data ? JSON.stringify(data) : null;
    });
    const [secrets, setSecrets] = useState(() => last(() => api.secrets()) ?? {});
    const [devices, setDevices] = useState(() => last(() => api.audioDevices()) ?? []);
    const [saving, setSaving] = useState(false);

    const toast = useToast();
    const { refreshOverview } = useBrain();
    const loadedOnce = useRef(false);
    const loaded = useRef(config !== null);

    const loadSecrets = useCallback(() => {
        api.secrets().then(setSecrets).catch(() => { });
    }, []);

    const load = useCallback(async () => {
        try {
            const data = await api.config();
            // what was edited before leaving the page goes back over what is there now
            setConfig(applyChanges(data, draft.read()));
            setSaved(JSON.stringify(data));
            loaded.current = true;
        } catch (e) {
            toast.error(t('settings.couldNotReadTheSettings'), e.message);
            setConfig((was) => was ?? {});
            setSaved((was) => was ?? '{}');
        }
        loadSecrets();
        api.audioDevices().then(setDevices).catch(() => { });
    }, [toast, loadSecrets]);

    useEffect(() => {
        if (loadedOnce.current) return;
        loadedOnce.current = true;
        load();
    }, [load]);

    const dirty = useMemo(
        () => Boolean(config && saved && JSON.stringify(config) !== saved),
        [config, saved],
    );

    // only once something was read: an empty page must not forget the held edits
    useEffect(() => {
        if (loaded.current && config && saved) draft.keep(changes(JSON.parse(saved), config));
    }, [config, saved]);

    const update = useCallback((key, value) => {
        setConfig((prev) => ({ ...prev, [key]: value }));
    }, []);

    const updateSkill = useCallback((skill, key, value) => {
        setConfig((prev) => ({
            ...prev,
            skills: { ...prev.skills, [skill]: { ...prev.skills?.[skill], [key]: value } },
        }));
    }, []);

    const save = async () => {
        setSaving(true);
        try {
            const result = await api.saveConfig(config);
            // before the note about it, which is then in the new language already
            chooseLanguage(config.language);
            if (result.restart_required) {
                toast.info(t('settings.savedRestartToApply'), t('settings.switchingProviderNeedsThe'));
            } else {
                toast.success(t('settings.settingsSaved'), t('settings.sheIsAlreadyUsingThem'));
            }
            (result.warnings || []).forEach((warning) => toast.info(t('settings.worthChecking'), said(warning)));
            loadSecrets();
            await refreshOverview();
            // the page holds one object while embedded sections save their own:
            // read back what the server holds so the next save cannot write
            // values a section already replaced
            try {
                const fresh = await api.config();
                setConfig(fresh);
                setSaved(JSON.stringify(fresh));
            } catch { /* the save itself succeeded; this is just hygiene */ }
        } catch (e) {
            toast.error(t('common.nothingWasSaved'), e.message);
        } finally {
            setSaving(false);
        }
    };

    // a change the server already saved on its own (choosing a model): both copies take it,
    // so it neither reads as unsaved nor gets written back over by the next save
    const adoptSaved = useCallback((mutate) => {
        setConfig((prev) => mutate(prev));
        setSaved((prev) => (prev ? JSON.stringify(mutate(JSON.parse(prev))) : prev));
    }, []);

    const discard = () => {
        setConfig(JSON.parse(saved));
        toast.info(t('settings.changesDiscarded'));
    };

    // ctrl/cmd+s saves, as anywhere else something is being edited
    const onKey = useEffectEvent((event) => onSaveKey(event, dirty && !saving ? save : null));
    useEffect(() => {
        const onKeyDown = (event) => onKey(event);
        window.addEventListener('keydown', onKeyDown);
        return () => window.removeEventListener('keydown', onKeyDown);
    }, []);

    const current = section ? SETTINGS_SECTIONS.find((s) => s.id === section) || null : null;
    const matches = new Set(searchSettings(filter).map((s) => s.id));
    // the two that save nothing into the config
    const own = { access: AccessSection, appearance: AppearanceSection };
    const Section = current ? own[current.id] || SECTIONS[current.id] : null;

    return (
        <div className="flex h-full min-h-0 gap-2.5">
            <Glass quiet className="hidden w-56 shrink-0 flex-col overflow-hidden rounded-b3 lg:flex">
                <div className="shrink-0 border-b border-line p-2">
                    <SearchBox value={filter} onChange={setFilter} onEnter={() => {
                        const [first] = searchSettings(filter);
                        if (first) { navigate(`/dashboard/settings/${first.id}`); setFilter(''); }
                    }} />
                </div>
                <nav aria-label={t('common.settings')} className="min-h-0 flex-1 overflow-y-auto p-2">
                    <NavLink
                        to="/dashboard/settings"
                        end
                        className={({ isActive }) => cn(
                            'mb-2 flex items-center gap-2.5 rounded-b2 px-2.5 py-1.5 text-[13px] font-medium transition-colors',
                            isActive ? 'bg-fill-3 text-text' : 'text-dim hover:bg-fill-2 hover:text-text',
                        )}
                    >
                        <span className="grid h-6 w-6 place-items-center rounded-b1 bg-fill-2"><Search size={13} /></span>
                        {t('settings.allSettings')}
                    </NavLink>
                    {SETTINGS_GROUPS.map((group) => {
                        const shown = group.sections.filter((item) => matches.has(item.id));
                        if (shown.length === 0) return null;
                        return (
                            <div key={group.label} className="mt-3 first:mt-0">
                                <p className="px-2.5 pb-1 eyebrow text-faint">{group.label}</p>
                                {shown.map((item) => {
                                    const Icon = item.icon;
                                    return (
                                        <NavLink
                                            key={item.id}
                                            to={`/dashboard/settings/${item.id}`}
                                            title={item.hint}
                                            onPointerEnter={() => SECTIONS[item.id]?.sendFor?.()}
                                            className={({ isActive }) => cn(
                                                'flex items-center gap-2.5 rounded-b2 px-2.5 py-1.5 text-[13px] font-medium transition-colors',
                                                isActive
                                                    ? 'bg-fill-3 text-text'
                                                    : 'text-dim hover:bg-fill-2 hover:text-text',
                                            )}
                                        >
                                            {({ isActive }) => (
                                                <>
                                                    <span
                                                        className="grid h-6 w-6 shrink-0 place-items-center rounded-b1"
                                                        style={isActive
                                                            ? { background: 'var(--vital-soft)', color: 'var(--vital)' }
                                                            : { background: 'var(--fill-2)' }}
                                                    >
                                                        <Icon size={13} />
                                                    </span>
                                                    <span className="truncate">{item.label}</span>
                                                </>
                                            )}
                                        </NavLink>
                                    );
                                })}
                            </div>
                        );
                    })}
                    {matches.size === 0 && (
                        <p className="px-2.5 py-3 text-[12px] leading-snug text-faint">
                            <Rich id="settings.noSettingIsAboutTry" values={{ filter }} tags={{ action: (text) => <button type="button" className="underline hover:text-text" onClick={() => setFilter('')}>{text}</button> }} />
                        </p>
                    )}
                </nav>
            </Glass>

            <div className="flex min-w-0 flex-1 flex-col gap-2.5">
                <Glass quiet className="shrink-0 rounded-b3 p-2 lg:hidden">
                    <Select
                        aria-label={t('settings.settingsSection')}
                        value={current?.id || ''}
                        onChange={(e) => navigate(`/dashboard/settings/${e.target.value}`)}
                    >
                        <option value="">{t('settings.allSettings')}</option>
                        {SETTINGS_GROUPS.map((group) => (
                            <optgroup key={group.label} label={group.label}>
                                {group.sections.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
                            </optgroup>
                        ))}
                    </Select>
                </Glass>

                <div className="min-h-0 flex-1 overflow-y-auto pr-0.5">
                    {!current ? (
                        <SettingsHome missing={section} />
                    ) : (
                        <div className="mx-auto w-full max-w-2xl pb-24">
                            <SectionHeader section={current} />

                            {config === null ? (
                                <div className="space-y-3">
                                    <Skeleton className="h-24" />
                                    <Skeleton className="h-40" />
                                    <Skeleton className="h-32" />
                                </div>
                            ) : (
                                <Section
                                    config={config}
                                    update={update}
                                    updateSkill={updateSkill}
                                    secrets={secrets}
                                    devices={devices}
                                    setConfig={setConfig}
                                    adoptSaved={adoptSaved}
                                />
                            )}

                            <SectionPager id={current.id} />
                        </div>
                    )}
                </div>
            </div>

            <AnimatePresence>
                {dirty && (
                    <div className="pointer-events-none fixed inset-x-0 bottom-[max(1rem,env(safe-area-inset-bottom))] z-40 flex justify-center px-4">
                        <MotionGlass
                            material="thick"
                            initial={{ opacity: 0, y: 20 }}
                            animate={{ opacity: 1, y: 0 }}
                            exit={{ opacity: 0, y: 20 }}
                            transition={SURFACE}
                            className="pointer-events-auto flex max-w-full items-center gap-1.5 rounded-full py-2 pl-4 pr-2 sm:gap-3 sm:pl-5"
                        >
                            <span className="text-[13px] leading-tight text-dim">{t('common.unsavedChanges')}</span>
                            <Button variant="ghost" size="sm" onClick={discard}>
                                <RotateCcw size={13} /> {t('common.discard')}
                            </Button>
                            <Button variant="primary" size="sm" onClick={save} loading={saving}>
                                <Save size={13} /> {t('common.save')}
                            </Button>
                        </MotionGlass>
                    </div>
                )}
            </AnimatePresence>
        </div>
    );
}

function SearchBox({ value, onChange, onEnter, autoFocus, large }) {
    return (
        <label
            className={cn(
                'flex items-center gap-2 rounded-b2 border border-line bg-fill px-2.5 text-dim transition-colors focus-within:border-line-strong',
                large ? 'h-11' : 'h-8',
            )}
        >
            <Search size={large ? 16 : 13} className="shrink-0 text-faint" />
            <input
                autoFocus={autoFocus}
                value={value}
                onChange={(e) => onChange(e.target.value)}
                onKeyDown={(e) => {
                    if (e.key === 'Enter') onEnter?.();
                    if (e.key === 'Escape') onChange('');
                }}
                placeholder={large ? t('settings.whatDoYouWantTo') : t('settings.findASetting')}
                aria-label={t('settings.findASetting')}
                className={cn('bare w-full bg-transparent text-text outline-none placeholder:text-faint', large ? 'text-sm' : 'text-[12px]')}
            />
            {value && (
                <button type="button" aria-label={t('settings.clear')} onClick={() => onChange('')} className="text-faint hover:text-text">
                    <X size={13} />
                </button>
            )}
        </label>
    );
}

/**
 * The front page of settings: every section at once, with its icon and what it
 * is for, and a search that knows what each one is about.
 */
function SettingsHome({ missing }) {
    const [query, setQuery] = useState('');
    const navigate = useNavigate();
    const found = new Set(searchSettings(query).map((s) => s.id));
    const first = searchSettings(query)[0];

    return (
        <div className="@container mx-auto w-full max-w-4xl pb-24">
            <header className="mb-5">
                <h1 className="font-display text-2xl font-bold tracking-tight text-text">{t('common.settings')}</h1>
                <p className="mt-1 text-[13px] text-dim">
                    <Rich id="settings.everythingSheCanBeTold" tags={{ link: (text) => <Link to="/dashboard/skills" className="underline hover:text-text">{text}</Link> }} />
                </p>
            </header>

            {missing && (
                <p className="mb-4 rounded-b2 border border-line bg-fill px-3 py-2 text-[12px] text-dim">
                    {t('settings.thereIsNoSectionCalled', { missing })}
                </p>
            )}

            <div className="mb-6">
                <SearchBox
                    large
                    autoFocus
                    value={query}
                    onChange={setQuery}
                    onEnter={() => first && navigate(`/dashboard/settings/${first.id}`)}
                />
                {query && first && (
                    <p className="mt-2 flex items-center gap-1.5 px-1 text-[12px] text-faint">
                        <CornerDownLeft size={11} /> {t('settings.enterOpens', { label: first.label })}
                    </p>
                )}
            </div>

            {SETTINGS_GROUPS.map((group) => {
                const shown = group.sections.filter((s) => found.has(s.id));
                if (shown.length === 0) return null;
                return (
                    <section key={group.label} className="mb-6">
                        <h2 className="mb-2 px-1 eyebrow text-faint">{group.label}</h2>
                        <div className="grid gap-2.5 @lg:grid-cols-2 @3xl:grid-cols-3">
                            {shown.map((item) => {
                                const Icon = item.icon;
                                return (
                                    <Link key={item.id} to={`/dashboard/settings/${item.id}`} className="group">
                                        <Glass quiet className="flex h-full items-start gap-3 rounded-b3 p-3.5 transition-colors group-hover:border-line-strong">
                                            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-b2 bg-fill-2 text-dim transition-colors group-hover:text-text">
                                                <Icon size={17} />
                                            </span>
                                            <span className="min-w-0 flex-1">
                                                <span className="flex items-center gap-1 text-[13px] font-semibold text-text">
                                                    {item.label}
                                                    <ArrowRight size={13} className="ml-auto shrink-0 text-faint opacity-0 transition-opacity group-hover:opacity-100 pointer-coarse:opacity-100" />
                                                </span>
                                                <span className="mt-0.5 block text-[12px] leading-snug text-faint">{item.hint}</span>
                                            </span>
                                        </Glass>
                                    </Link>
                                );
                            })}
                        </div>
                    </section>
                );
            })}

            {found.size === 0 && (
                <p className="py-10 text-center text-[13px] text-faint">
                    <Rich id="settings.nothingIsAboutTheDocs" values={{ query }} tags={{ link: (text) => <a href={LINKS.docs} target="_blank" rel="noreferrer" className="underline hover:text-text">{text}</a> }} />
                </p>
            )}
        </div>
    );
}

/** The section's name, what it is for, where it is explained and what goes with it. */
function SectionHeader({ section }) {
    const Icon = section.icon;
    return (
        <header className="mb-5">
            <div className="flex items-start gap-3">
                <span
                    className="grid h-11 w-11 shrink-0 place-items-center rounded-b2"
                    style={{ background: 'var(--vital-soft)', color: 'var(--vital)' }}
                >
                    <Icon size={20} />
                </span>
                <div className="min-w-0 flex-1">
                    <h1 className="font-display text-2xl font-bold tracking-tight text-text">{section.label}</h1>
                    <p className="mt-0.5 text-[13px] text-dim">{section.hint}</p>
                </div>
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-1.5">
                <a
                    href={docsPage(section.docs)}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex h-7 items-center gap-1.5 rounded-full border border-line px-2.5 text-[12px] font-semibold text-dim transition-colors hover:border-line-strong hover:text-text"
                >
                    <BookOpen size={12} /> {t('settings.howThisWorks')}
                </a>
                {(section.related || []).map((link) => (
                    <RelatedLink key={link.label} link={link} />
                ))}
            </div>
        </header>
    );
}

function RelatedLink({ link }) {
    const className = 'inline-flex h-7 items-center gap-1.5 rounded-full border border-line px-2.5 text-[12px] font-semibold text-dim transition-colors hover:border-line-strong hover:text-text';
    if (link.href) {
        return (
            <a href={link.href} target="_blank" rel="noreferrer" className={className}>
                {link.label} <ArrowUpRight size={12} />
            </a>
        );
    }
    return (
        <Link to={link.to} className={className}>
            {link.label} <ArrowRight size={12} />
        </Link>
    );
}

/** Reading the sections in order, the way somebody setting her up for the first time does. */
function SectionPager({ id }) {
    const { previous, next } = neighbours(id);
    return (
        <nav aria-label={t('settings.otherSections')} className="mt-6 grid grid-cols-2 gap-2.5">
            {previous ? (
                <Link to={`/dashboard/settings/${previous.id}`} className="group rounded-b3 border border-line p-3 transition-colors hover:border-line-strong hover:bg-fill">
                    <span className="flex items-center gap-1 eyebrow text-faint"><ArrowLeft size={11} /> {t('settings.previous')}</span>
                    <span className="mt-1 block truncate text-[13px] font-semibold text-dim group-hover:text-text">{previous.label}</span>
                </Link>
            ) : <span />}
            {next ? (
                <Link to={`/dashboard/settings/${next.id}`} className="group rounded-b3 border border-line p-3 text-right transition-colors hover:border-line-strong hover:bg-fill">
                    <span className="flex items-center justify-end gap-1 eyebrow text-faint">{t('common.next')} <ArrowRight size={11} /></span>
                    <span className="mt-1 block truncate text-[13px] font-semibold text-dim group-hover:text-text">{next.label}</span>
                </Link>
            ) : <span />}
        </nav>
    );
}
