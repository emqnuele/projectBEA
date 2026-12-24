import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { motion } from 'framer-motion';
import {
    ArrowUpRight, BookOpen, Boxes, Clapperboard, Coins, Download, Gamepad2, Globe, HeartHandshake, MessageCircle, MonitorPlay, Moon, Radio, Send,
    Settings2, Terminal, Tv, Users, Volume2, CirclePlay,
} from 'lucide-react';
import { docsPage, LINKS } from '../lib/links';
import { useMinecraftConsole } from '../state/ConsoleProvider';
import { api } from '../api';
import { grouped } from '../lib/abilities';
import { cn, fluxOf } from '../lib/cn';
import { clockTime, titleCase } from '../lib/format';
import { useBrain } from '../state/BrainProvider';
import { useToast } from '../state/ToastProvider';
import UsePanel from '../components/abilities/UsePanel';
import { Glass, MotionGlass } from '../components/glass/Glass';
import { Button, Switch } from '../components/ui/controls';
import { Badge, Skeleton } from '../components/ui/feedback';

// what each ability actually does, in the operator's words
const CATALOGUE = {
    speak: {
        docs: 'skills/speak',
        icon: Volume2, title: 'Voice',
        blurb: 'Turn it off and she never talks out loud: she only writes.',
        settings: 'speak',
        parts: [
            { key: 'aloud', label: 'On this computer' },
            { key: 'calls', label: 'In Discord calls' },
        ],
    },
    monologue: {
        docs: 'skills/monologue',
        icon: Radio, title: 'Idle thoughts',
        blurb: 'She says something on her own when the room has gone quiet for a while.',
        settings: 'monologue',
    },
    memory: {
        docs: 'skills/memory',
        icon: Users, title: 'Memory',
        blurb: 'Person cards, the diary and semantic recall. Without this she forgets everyone between sessions.',
        settings: 'memory',
    },
    social_memory: {
        docs: 'skills/social',
        icon: HeartHandshake, title: 'Social memory',
        blurb: 'Keeps track of who is who across platforms and how she feels about them.',
        settings: 'social_memory',
    },
    dream: {
        docs: 'skills/dream',
        icon: Moon, title: 'Dreaming',
        blurb: 'While asleep she rereads the day, writes people down and works out things about herself.',
        settings: 'dream',
    },
    minecraft: {
        docs: 'skills/minecraft',
        icon: Gamepad2, title: 'Minecraft',
        blurb: 'A body on a vanilla server. She plays, and talks to people in the game chat.',
        settings: 'world',
    },
    screen: {
        docs: 'skills/screen',
        icon: MonitorPlay, title: 'Screen',
        blurb: 'She sees your screen while you play or work, and comments on it. Off until you allow it: it goes to the model.',
        settings: 'screen',
    },
    director: {
        docs: 'skills/director',
        icon: Clapperboard, title: 'Director',
        blurb: 'She switches OBS scenes, runs polls and predictions, and clips the big moments.',
        settings: 'director',
    },
    twitch: {
        docs: 'skills/twitch',
        icon: Tv, title: 'Twitch',
        blurb: 'Reads your Twitch chat and answers the parts that concern her.',
        settings: 'twitch',
    },
    youtube: {
        docs: 'skills/youtube',
        icon: CirclePlay, title: 'YouTube',
        blurb: 'Reads the live chat of your stream, and notices super chats and new members.',
        settings: 'youtube',
    },
    donations: {
        docs: 'skills/donations',
        icon: Coins, title: 'Donations',
        blurb: 'Alerts reach her as perceptions, so she can react to them live.',
        settings: 'donations',
    },
    web: {
        docs: 'skills/web',
        icon: Globe, title: 'Web',
        blurb: 'She can search the web and read pages. Off until you allow it: pages are written by strangers.',
        settings: 'web',
    },
    telegram: {
        docs: 'skills/telegram',
        icon: Send, title: 'Telegram',
        blurb: 'Private conversations that run beside everything else.',
        settings: 'telegram',
    },
    discord: {
        docs: 'skills/discord',
        icon: MessageCircle, title: 'Discord',
        blurb: 'Channels and private messages, and voice calls if her voice is allowed in them.',
        settings: 'discord',
    },
};

// the voice call reports itself under the platform's name
const SOURCES = new Set([...Object.keys(CATALOGUE), 'discord']);

const discordReady = (skills) => Boolean(skills?.discord?.config?.token);

const fromAbility = (event) => event.category === 'skill'
    || (event.category === 'error' && SOURCES.has(event.source));

export default function SkillsPage() {
    const [skills, setSkills] = useState(null);
    const [use, setUse] = useState(null);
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
            setSkills({});
            toast.error('Could not read her abilities', e.message);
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
            toast.success(`${CATALOGUE[name]?.title || titleCase(name)} ${enable ? 'on' : 'off'}`);
            await Promise.all([refreshOverview(), api.use().then(setUse)]);
        } catch (e) {
            setSkills((prev) => ({ ...prev, [name]: { ...prev[name], enabled: !enable } }));
            toast.error('That switch did not take', e.message);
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
            toast.error('That switch did not take', e.message);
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
                                                        ? <Badge color="var(--flux-act)" dot>running</Badge>
                                                        : runtime.enabled
                                                            ? <Badge dot>idle</Badge>
                                                            : <Badge color="var(--flux-mute)">off</Badge>}
                                                </p>
                                            </div>
                                            <Switch
                                                checked={runtime.enabled}
                                                disabled={busy === name}
                                                onChange={(value) => toggle(name, value)}
                                                label={`Turn ${meta.title} ${runtime.enabled ? 'off' : 'on'}`}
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

                                        <div className="mt-auto flex items-center gap-2 pt-3.5">
                                            {name === 'discord' && (
                                                <Button
                                                    size="sm" variant={discordReady(skills) ? 'outline' : 'primary'}
                                                    onClick={() => navigate('/dashboard/skills/discord')}
                                                >
                                                    {discordReady(skills) ? 'How to reach her' : 'Bring her there'}
                                                </Button>
                                            )}
                                            {meta.settings && (
                                                <Link
                                                    to={`/dashboard/settings/${meta.settings}`}
                                                    className="inline-flex h-8 items-center gap-1.5 rounded-b1 px-2.5 text-xs
                                                               font-semibold text-dim transition-colors hover:bg-fill-2 hover:text-text"
                                                >
                                                    <Settings2 size={13} /> Configure
                                                </Link>
                                            )}
                                            {name === 'minecraft' && gameConsole.available && (
                                                <Button size="sm" variant="outline" onClick={gameConsole.open}>
                                                    <Terminal size={13} /> Console
                                                </Button>
                                            )}
                                            {name === 'minecraft' && (
                                                <a
                                                    href={LINKS.modLatest}
                                                    target="_blank"
                                                    rel="noreferrer"
                                                    title="The newest BeaCraft jar, on Modrinth"
                                                    className="inline-flex h-8 items-center gap-1.5 rounded-b1 px-2.5 text-xs font-semibold text-dim transition-colors hover:bg-fill-2 hover:text-text"
                                                >
                                                    <Download size={13} /> Get the mod
                                                </a>
                                            )}
                                            {meta.docs !== undefined && (
                                                <a
                                                    href={docsPage(meta.docs)}
                                                    target="_blank"
                                                    rel="noreferrer"
                                                    aria-label={`How ${meta.title} works`}
                                                    title={`How ${meta.title} works, in the docs`}
                                                    className="ml-auto inline-flex h-8 items-center gap-1 rounded-b1 px-2 text-xs font-semibold text-faint transition-colors hover:bg-fill-2 hover:text-text"
                                                >
                                                    <BookOpen size={13} /> Docs <ArrowUpRight size={11} />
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
                <h2 className="mb-3 font-display text-[13px] font-semibold text-text">What they have been doing</h2>
                {recent.length === 0 ? (
                    <p className="py-6 text-center text-[12px] text-faint">
                        No ability has done anything yet this run.
                    </p>
                ) : (
                    <ul className="divide-y divide-[color:var(--line)]">
                        {recent.map((event) => {
                            const flux = fluxOf(event);
                            return (
                                <li key={event.id} className="flex items-start gap-3 py-2">
                                    <span className="tnum shrink-0 pt-px font-mono text-[10px] text-faint">
                                        {clockTime(event.timestamp)}
                                    </span>
                                    <span
                                        className="w-16 shrink-0 truncate font-mono text-[10px]"
                                        style={{ color: flux.color }}
                                    >
                                        {event.source}
                                    </span>
                                    <span className={cn(
                                        'min-w-0 flex-1 break-words font-mono text-[11px]',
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
