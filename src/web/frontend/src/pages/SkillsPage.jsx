import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { motion } from 'framer-motion';
import {
    ArrowUpRight, BookOpen, Boxes, Clapperboard, Coins, Download, Gamepad2, Globe, HeartHandshake, MessageCircle, MonitorPlay, Moon, Radio, Send,
    Settings2, Terminal, Tv, Users, Volume2, CirclePlay,
} from 'lucide-react';
import { docsPage, LINKS } from '../lib/links';
import { useMinecraftConsole } from '../state/ConsoleProvider';
import { api, last } from '../api';
import { grouped } from '../lib/abilities';
import { cn, fluxOf } from '../lib/cn';
import { clockTime, titleCase } from '../lib/format';
import { useBrain } from '../state/BrainProvider';
import { useToast } from '../state/ToastProvider';
import UsePanel from '../components/abilities/UsePanel';
import { Glass, MotionGlass } from '../components/glass/Glass';
import { Button, Switch } from '../components/ui/controls';
import { Badge, Skeleton } from '../components/ui/feedback';
import { t } from '../i18n/index.js';

// what each ability actually does, in the operator's words
const CATALOGUE = {
    speak: {
        docs: 'skills/speak',
        icon: Volume2, get title() { return t('common.voice'); },
        get blurb() { return t('skills.turnItOffAndShe'); },
        settings: 'speak',
        parts: [
            { key: 'aloud', get label() { return t('skills.onThisComputer'); } },
            { key: 'calls', get label() { return t('skills.inDiscordCalls'); } },
        ],
    },
    monologue: {
        docs: 'skills/monologue',
        icon: Radio, get title() { return t('skills.idleThoughts'); },
        get blurb() { return t('skills.sheSaysSomethingOnHer'); },
        settings: 'monologue',
    },
    memory: {
        docs: 'skills/memory',
        icon: Users, get title() { return t('common.memory'); },
        get blurb() { return t('skills.personCardsTheDiaryAnd'); },
        settings: 'memory',
    },
    social_memory: {
        docs: 'skills/social',
        icon: HeartHandshake, get title() { return t('skills.socialMemory'); },
        get blurb() { return t('skills.keepsTrackOfWhoIs'); },
        settings: 'social_memory',
    },
    dream: {
        docs: 'skills/dream',
        icon: Moon, get title() { return t('nav.dreaming'); },
        get blurb() { return t('skills.whileAsleepSheRereadsThe'); },
        settings: 'dream',
    },
    minecraft: {
        docs: 'skills/minecraft',
        icon: Gamepad2, title: 'Minecraft',
        get blurb() { return t('skills.aBodyOnAVanilla'); },
        settings: 'world',
    },
    screen: {
        docs: 'skills/screen',
        icon: MonitorPlay, get title() { return t('skills.screen'); },
        get blurb() { return t('skills.sheSeesYourScreenWhile'); },
        settings: 'screen',
    },
    director: {
        docs: 'skills/director',
        icon: Clapperboard, get title() { return t('skills.director'); },
        get blurb() { return t('skills.sheSwitchesObsScenesRuns'); },
        settings: 'director',
    },
    twitch: {
        docs: 'skills/twitch',
        icon: Tv, title: 'Twitch',
        get blurb() { return t('skills.readsYourTwitchChatAnd'); },
        settings: 'twitch',
    },
    youtube: {
        docs: 'skills/youtube',
        icon: CirclePlay, title: 'YouTube',
        get blurb() { return t('skills.readsTheLiveChatOf'); },
        settings: 'youtube',
    },
    donations: {
        docs: 'skills/donations',
        icon: Coins, get title() { return t('common.donations'); },
        get blurb() { return t('skills.alertsReachHerAsPerceptions'); },
        settings: 'donations',
    },
    web: {
        docs: 'skills/web',
        icon: Globe, get title() { return t('skills.web'); },
        get blurb() { return t('skills.sheCanSearchTheWeb'); },
        settings: 'web',
    },
    telegram: {
        docs: 'skills/telegram',
        icon: Send, title: 'Telegram',
        get blurb() { return t('skills.privateConversationsThatRun'); },
        settings: 'telegram',
    },
    discord: {
        docs: 'skills/discord',
        icon: MessageCircle, title: 'Discord',
        get blurb() { return t('skills.channelsAndPrivateMessages'); },
        settings: 'discord',
    },
};

// the voice call reports itself under the platform's name
const SOURCES = new Set([...Object.keys(CATALOGUE), 'discord']);

const discordReady = (skills) => Boolean(skills?.discord?.config?.token);

const fromAbility = (event) => event.category === 'skill'
    || (event.category === 'error' && SOURCES.has(event.source));

export default function SkillsPage() {
    const [skills, setSkills] = useState(() => last(() => api.skills()) ?? null);
    const [use, setUse] = useState(() => last(() => api.use()) ?? null);
    const gameConsole = useMinecraftConsole();
    const [busy, setBusy] = useState(null);

    const { events, refreshOverview } = useBrain();
    const toast = useToast();
    const navigate = useNavigate();

    const load = useCallback(async () => {
        try {
            const [runtime, purpose] = await Promise.all([
                api.skills(), api.use().catch(() => null),
            ]);
            setSkills(runtime);
            setUse(purpose);
        } catch (e) {
            setSkills((was) => was ?? {});
            toast.error(t('skills.couldNotReadHerAbilities'), e.message);
        }
    }, [toast]);

    useEffect(() => {
        load();
        const timer = setInterval(() => api.skills().then(setSkills).catch(() => { }), 5000);
        return () => clearInterval(timer);
    }, [load]);

    const toggle = async (name, enable) => {
        // on without a bot is on and nowhere: the switch leads to getting one
        if (name === 'discord' && enable && !discordReady(skills)) {
            navigate('/dashboard/skills/discord');
            return;
        }
        setBusy(name);
        // optimistic: the switch must answer the finger, not the round trip
        setSkills((prev) => ({ ...prev, [name]: { ...prev[name], enabled: enable } }));
        try {
            await api.toggleSkill(name, enable);
            toast.success(t(enable ? 'skills.isOn' : 'skills.isOff', { title: CATALOGUE[name]?.title || titleCase(name) }));
            await Promise.all([refreshOverview(), api.use().then(setUse)]);
        } catch (e) {
            setSkills((prev) => ({ ...prev, [name]: { ...prev[name], enabled: !enable } }));
            toast.error(t('skills.thatSwitchDidNotTake'), e.message);
        } finally {
            setBusy(null);
        }
    };

    const togglePart = async (name, part, value) => {
        setBusy(name);
        const put = (next) => setSkills((prev) => ({
            ...prev, [name]: { ...prev[name], config: { ...prev[name].config, [part]: next } },
        }));
        put(value);
        try {
            await api.saveSettings(name, { [part]: value });
            setUse(await api.use());
        } catch (e) {
            put(!value);
            toast.error(t('skills.thatSwitchDidNotTake'), e.message);
        } finally {
            setBusy(null);
        }
    };

    const useChanged = async (next) => {
        if (next) setUse(next);
        await Promise.all([load(), refreshOverview()]);
    };

    const recent = useMemo(() => events.filter(fromAbility).slice(0, 12), [events]);

    if (skills === null) {
        return (
            <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
                {[0, 1, 2, 3, 4, 5].map((i) => <Skeleton key={i} className="h-36" />)}
            </div>
        );
    }

    const titleOf = (key) => CATALOGUE[key]?.title || titleCase(key);

    return (
        <div className="flex h-full flex-col gap-2.5 overflow-y-auto pr-0.5">
            {use && <UsePanel use={use} skills={skills} titleOf={titleOf} onChanged={useChanged} />}

            {grouped(skills).map(({ title, entries }) => (
                <section key={title} aria-label={title} className="space-y-2">
                    <h2 className="px-1 pt-2 font-display text-[13px] font-semibold text-text">{title}</h2>
                    <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
                        {entries.map(([name, runtime], index) => {
                            const meta = CATALOGUE[name] || { icon: Boxes, title: titleCase(name), blurb: '', settings: null };
                            const Icon = meta.icon;
                            return (
                                <motion.div
                                    key={name}
                                    initial={{ y: 10 }}
                                    animate={{ y: 0 }}
                                    transition={{ delay: Math.min(index * 0.04, 0.32) }}
                                >
                                    <MotionGlass quiet initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ delay: Math.min(index * 0.04, 0.32) }} className="flex h-full flex-col rounded-b3 p-4">
                                        <div className="flex items-start gap-3">
                                            <span
                                                className="grid h-9 w-9 shrink-0 place-items-center rounded-b2"
                                                style={{
                                                    background: runtime.active
                                                        ? 'color-mix(in srgb, var(--flux-act) 14%, transparent)'
                                                        : 'var(--fill-2)',
                                                    color: runtime.active ? 'var(--flux-act)' : 'var(--text-faint)',
                                                }}
                                            >
                                                <Icon size={17} />
                                            </span>
                                            <div className="min-w-0 flex-1">
                                                <p className="truncate font-display text-sm font-semibold text-text">{meta.title}</p>
                                                <p className="mt-0.5">
                                                    {runtime.active
                                                        ? <Badge color="var(--flux-act)" dot>{t('skills.running')}</Badge>
                                                        : runtime.enabled
                                                            ? <Badge dot>{t('skills.idle')}</Badge>
                                                            : <Badge color="var(--flux-mute)">{t('skills.off')}</Badge>}
                                                </p>
                                            </div>
                                            <Switch
                                                checked={runtime.enabled}
                                                disabled={busy === name}
                                                onChange={(value) => toggle(name, value)}
                                                label={t(runtime.enabled ? 'skills.turnOff' : 'skills.turnOn', { title: meta.title })}
                                            />
                                        </div>

                                        <p className="mt-3 text-[12px] leading-relaxed text-dim">{meta.blurb}</p>

                                        {meta.parts && (
                                            <ul className="mt-3 space-y-2">
                                                {meta.parts.map(({ key, label }) => (
                                                    <li key={key} className="flex items-center justify-between gap-3 text-[12px] text-text">
                                                        {label}
                                                        <Switch
                                                            checked={runtime.enabled && runtime.config?.[key] !== false}
                                                            disabled={!runtime.enabled || busy === name}
                                                            onChange={(value) => togglePart(name, key, value)}
                                                            label={`${meta.title}: ${label}`}
                                                        />
                                                    </li>
                                                ))}
                                            </ul>
                                        )}

                                        <div className="mt-auto flex flex-wrap items-center gap-x-1 gap-y-1.5 pt-3.5">
                                            {name === 'discord' && (
                                                <Button
                                                    size="sm" variant={discordReady(skills) ? 'outline' : 'primary'}
                                                    onClick={() => navigate('/dashboard/skills/discord')}
                                                >
                                                    {discordReady(skills) ? t('skills.howToReachHer') : t('skills.bringHerThere')}
                                                </Button>
                                            )}
                                            {meta.settings && (
                                                <Link
                                                    to={`/dashboard/settings/${meta.settings}`}
                                                    className="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-b1 px-2.5 text-xs
                                                               font-semibold text-dim transition-colors hover:bg-fill-2 hover:text-text"
                                                >
                                                    <Settings2 size={13} /> {t('skills.configure')}
                                                </Link>
                                            )}
                                            {name === 'minecraft' && gameConsole.available && (
                                                <Button size="sm" variant="outline" onClick={gameConsole.open}>
                                                    <Terminal size={13} /> {t('skills.console')}
                                                </Button>
                                            )}
                                            {name === 'minecraft' && (
                                                <a
                                                    href={LINKS.modLatest}
                                                    target="_blank"
                                                    rel="noreferrer"
                                                    title={t('skills.theNewestBeacraftJarOn')}
                                                    className="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-b1 px-2.5 text-xs font-semibold text-dim transition-colors hover:bg-fill-2 hover:text-text"
                                                >
                                                    <Download size={13} /> {t('skills.getTheMod')}
                                                </a>
                                            )}
                                            {meta.docs !== undefined && (
                                                <a
                                                    href={docsPage(meta.docs)}
                                                    target="_blank"
                                                    rel="noreferrer"
                                                    aria-label={t('skills.howWorks', { title: meta.title })}
                                                    title={t('skills.howWorksInTheDocs', { title: meta.title })}
                                                    className="ml-auto inline-flex h-8 shrink-0 items-center gap-1 whitespace-nowrap rounded-b1 px-2 text-xs font-semibold text-faint transition-colors hover:bg-fill-2 hover:text-text"
                                                >
                                                    <BookOpen size={13} /> {t('skills.docs')} <ArrowUpRight size={11} />
                                                </a>
                                            )}
                                        </div>
                                    </MotionGlass>
                                </motion.div>
                            );
                        })}
                    </div>
                </section>
            ))}

            <Glass quiet className="rounded-b3 p-4">
                <h2 className="mb-3 font-display text-[13px] font-semibold text-text">{t('skills.whatTheyHaveBeenDoing')}</h2>
                {recent.length === 0 ? (
                    <p className="py-6 text-center text-[12px] text-faint">
                        {t('skills.noAbilityHasDoneAnything')}
                    </p>
                ) : (
                    <ul className="divide-y divide-[color:var(--line)]">
                        {recent.map((event) => {
                            const flux = fluxOf(event);
                            return (
                                <li key={event.id} className="flex items-start gap-3 py-2">
                                    <span className="tnum shrink-0 pt-px font-mono text-[11px] text-faint">
                                        {clockTime(event.timestamp)}
                                    </span>
                                    <span
                                        className="w-16 shrink-0 truncate font-mono text-[11px]"
                                        style={{ color: flux.color }}
                                    >
                                        {event.source}
                                    </span>
                                    <span className={cn(
                                        'min-w-0 flex-1 break-words font-mono text-[12px]',
                                        event.category === 'error' ? 'text-[color:var(--flux-err)]' : 'text-dim',
                                    )}>
                                        {event.message}
                                    </span>
                                </li>
                            );
                        })}
                    </ul>
                )}
            </Glass>
        </div>
    );
}
