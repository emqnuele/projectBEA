import {
    Activity, AudioLines, Blocks, BookUser, BrainCircuit, Brain, Clapperboard, Coins, Cpu, Ear, Eye, Gamepad2, Gauge, Globe, HeartHandshake,
    KeyRound, ListChecks, Lock, MessageCircle, MessageSquare, MonitorPlay, Moon, Palette, Radio, ScrollText, Send, Smile, Sparkles,
    Timer, Tv, Users, Video, Volume2, Wrench, CirclePlay,
} from 'lucide-react';
import { LINKS, docsPage } from './links.js';

/**
 * Every place in the dashboard, and where it is explained.
 *
 * `docs` is a slug of the docs site (see `docsPage`), so the help button on
 * each screen opens the page about that screen instead of the docs home.
 * `related` are the other screens that answer the questions this one raises:
 * a thing configured in one place and used in another must be reachable from
 * both, or only the person who wrote it can find it.
 * `behind` marks the screens about the engine rather than about her: they come
 * last, under their own heading.
 */
export const NAV = [
    {
        to: '/dashboard/companion', label: 'Companion', icon: MessageSquare, hint: 'See her, hear her, talk to her',
        docs: 'skills/speak',
        related: [
            { label: 'Her voice', to: '/dashboard/settings/voice' },
            { label: 'Hearing', to: '/dashboard/settings/hearing' },
            { label: 'Her body', to: '/dashboard/settings/stream' },
        ],
    },
    {
        to: '/dashboard/skills', label: 'Abilities', icon: Blocks, hint: 'What she is for, and what she is able to do',
        docs: 'skills/overview',
        related: [{ label: 'All settings', to: '/dashboard/settings' }],
    },
    {
        to: '/dashboard/plan', label: 'Today', icon: ListChecks, hint: "Today's objectives",
        docs: 'skills/plan',
        related: [{ label: 'Initiative', to: '/dashboard/settings/rhythm' }],
    },
    {
        to: '/dashboard/memory', label: 'Memory', icon: Users, hint: 'Who she knows and what she remembers',
        docs: 'skills/memory',
        related: [{ label: 'Memory settings', to: '/dashboard/settings/memory' }],
    },
    {
        to: '/dashboard/dreams', label: 'Dreams', icon: Moon, hint: 'What she went over and concluded in her sleep',
        docs: 'skills/dream',
        related: [{ label: 'Dreaming settings', to: '/dashboard/settings/dream' }],
    },
    {
        to: '/dashboard', end: true, label: 'Overview', icon: Gauge, hint: 'Everything at a glance',
        docs: '', behind: true,
    },
    {
        to: '/dashboard/activity', label: 'Activity', icon: Activity, hint: 'What she is perceiving and doing',
        docs: 'architecture#attention', behind: true,
        related: [{ label: 'Attention settings', to: '/dashboard/settings/attention' }],
    },
    {
        to: '/dashboard/usage', label: 'Usage', icon: Coins, hint: 'What she spends in tokens, and on what',
        docs: 'performance', behind: true,
        related: [
            { label: 'Models', to: '/dashboard/settings/models' },
            { label: 'Provider and keys', to: '/dashboard/settings/engine' },
        ],
    },
    {
        to: '/dashboard/maintenance', label: 'Maintenance', icon: Wrench, hint: 'Updates, and whether anything is broken',
        docs: 'updating', behind: true,
        related: [{ label: 'Provider and keys', to: '/dashboard/settings/engine' }],
    },
];

const ABILITIES = { label: 'Turn it on or off', to: '/dashboard/skills' };

export const SETTINGS_GROUPS = [
    {
        label: 'Who she is',
        sections: [
            {
                id: 'personality', label: 'Personality', icon: Sparkles, hint: 'Her name, her pronouns, who she is',
                docs: 'configuration', keywords: 'name character persona soul pronouns identity',
                related: [{ label: 'Talk to her', to: '/dashboard/companion' }],
            },
            {
                id: 'mind', label: 'Mind', icon: Brain, hint: 'Language and the files behind her',
                docs: 'languages', keywords: 'language prompt files soul operating manual',
            },
            {
                id: 'memory', label: 'Memory', icon: BookUser, hint: 'What she keeps and how she finds it',
                docs: 'skills/memory', keywords: 'people diary recall embedding remember',
                related: [{ label: 'Who she knows', to: '/dashboard/memory' }],
            },
            {
                id: 'social_memory', label: 'People', icon: HeartHandshake, hint: 'Knowing who is who, and how to treat them',
                docs: 'skills/social', keywords: 'social cards regulars friends who',
                related: [{ label: 'Who she knows', to: '/dashboard/memory' }, ABILITIES],
            },
            {
                id: 'dream', label: 'Dreaming', icon: Moon, hint: 'The nightly consolidation pass',
                docs: 'skills/dream', keywords: 'sleep consolidate night',
                related: [{ label: 'Her dreams', to: '/dashboard/dreams' }],
            },
            {
                id: 'affect', label: 'Mood', icon: Smile, hint: 'Whether what happens to her sticks',
                docs: 'architecture#mood', keywords: 'emotion affect feelings',
            },
        ],
    },
    {
        label: 'How she thinks',
        sections: [
            {
                id: 'engine', label: 'Provider', icon: KeyRound, hint: 'Keys and the default model',
                docs: 'modules/llm', keywords: 'api key openrouter openai groq google claude anthropic local ollama llm',
                related: [
                    { label: 'Check everything works', to: '/dashboard/maintenance' },
                    { label: 'What she costs', to: '/dashboard/usage' },
                ],
            },
            {
                id: 'models', label: 'Models', icon: Cpu, hint: 'Which models think for her, and how fast',
                docs: 'modules/llm', keywords: 'llm role pool fallback speed',
                related: [{ label: 'What she costs', to: '/dashboard/usage' }],
            },
            {
                id: 'consciousness', label: 'Window', icon: ScrollText, hint: 'The sliding window and the handoff',
                docs: 'architecture#the-sliding-window', keywords: 'context window handoff consciousness tokens',
            },
            {
                id: 'attention', label: 'Attention', icon: Eye, hint: 'What wakes her and what she lets pass',
                docs: 'architecture#attention', keywords: 'gate salience ignore wake',
                related: [{ label: 'What reached her', to: '/dashboard/activity' }],
            },
            {
                id: 'rhythm', label: 'Initiative', icon: Timer, hint: 'When she starts something herself',
                docs: 'configuration#rhythm', keywords: 'rhythm initiative proactive plan',
                related: [{ label: "Today's plan", to: '/dashboard/plan' }],
            },
            {
                id: 'monologue', label: 'Idle thoughts', icon: Radio, hint: 'What she says into a silence',
                docs: 'skills/monologue', keywords: 'monologue silence quiet topics talk alone idle',
                related: [ABILITIES],
            },
        ],
    },
    {
        label: 'Voice and stage',
        sections: [
            {
                id: 'speak', label: 'When she talks', icon: Volume2, hint: 'Whether she talks out loud, and where',
                docs: 'skills/speak', keywords: 'speak aloud talk out loud calls',
                related: [ABILITIES],
            },
            {
                id: 'voice', label: 'Voice', icon: AudioLines, hint: 'How she sounds and where the audio goes',
                docs: 'modules/tts', keywords: 'tts edge supertonic kokoro piper elevenlabs cartesia deepgram gemini orpheus pitch speed effects preset blend pronunciation backup speakers audio output device',
                related: [{ label: 'Hear her', to: '/dashboard/companion' }],
            },
            {
                id: 'hearing', label: 'Hearing', icon: Ear, hint: 'How speech becomes text',
                docs: 'modules/stt', keywords: 'stt microphone whisper parakeet sensevoice deepgram scribe voxtral transcription mic names vocabulary backup',
                related: [{ label: 'Try the microphone', to: '/dashboard/companion' }],
            },
            {
                id: 'tune', label: 'Fit to this PC', icon: Gauge, hint: 'Which voice and ears this machine runs best',
                docs: 'modules/tts#fit-to-this-pc', keywords: 'benchmark speed test fast slow performance cpu latency recommend best tune',
            },
            {
                id: 'stream', label: 'Stream', icon: Video, hint: 'OBS, the avatar and the text bubble',
                docs: 'modules/avatar', keywords: 'obs avatar vrm pngtuber vtube studio body caption bubble overlay',
                related: [
                    { label: 'The OBS link', to: '/dashboard/settings/access' },
                    { label: 'Setting up OBS', href: docsPage('modules/obs') },
                ],
            },
        ],
    },
    {
        label: 'Where she goes',
        sections: [
            {
                id: 'discord', label: 'Discord', icon: MessageCircle, hint: 'Voice, DMs and who she listens to',
                docs: 'skills/discord', keywords: 'bot token server channel voice call',
                related: [ABILITIES],
            },
            {
                id: 'telegram', label: 'Telegram', icon: Send, hint: 'Groups, DMs, photos and voice notes',
                docs: 'skills/telegram', keywords: 'bot token chat',
                related: [ABILITIES],
            },
            {
                id: 'twitch', label: 'Twitch', icon: Tv, hint: 'Chat, raids and subs',
                docs: 'skills/twitch', keywords: 'stream chat oauth raid sub',
                related: [ABILITIES],
            },
            {
                id: 'youtube', label: 'YouTube', icon: CirclePlay, hint: 'Live chat, super chats and members',
                docs: 'skills/youtube', keywords: 'stream chat super chat member raid google live',
                related: [ABILITIES],
            },
            {
                id: 'world', label: 'Minecraft', icon: Gamepad2, hint: 'Her body on the server',
                docs: 'skills/minecraft', keywords: 'game mod beacraft modrinth fabric neoforge forge console server',
                related: [
                    { label: 'Get the mod (latest)', href: LINKS.modLatest },
                    ABILITIES,
                ],
            },
            {
                id: 'screen', label: 'Screen', icon: MonitorPlay, hint: 'Watching while you play or work',
                docs: 'skills/screen', keywords: 'watch see vision eyes monitor desktop capture obs comment',
                related: [ABILITIES],
            },
            {
                id: 'director', label: 'Director', icon: Clapperboard, hint: 'Scenes, polls, predictions and clips',
                docs: 'skills/director', keywords: 'obs scene poll prediction payout confirm clip twitch stream replay buffer highlight',
                related: [ABILITIES],
            },
            {
                id: 'donations', label: 'Donations', icon: Coins, hint: 'The webhook that tells her about money',
                docs: 'skills/donations', keywords: 'webhook tip money kofi streamlabs',
                related: [ABILITIES],
            },
            {
                id: 'web', label: 'Web', icon: Globe, hint: 'Search and pages she may read',
                docs: 'skills/web', keywords: 'internet search browse pages',
                related: [ABILITIES],
            },
        ],
    },
    {
        label: 'This dashboard',
        sections: [
            {
                id: 'access', label: 'Access', icon: Lock, hint: 'Password, signing out and the OBS link',
                docs: 'security/online', keywords: 'password sign in login logout obs link stage key security',
            },
            {
                id: 'appearance', label: 'Appearance', icon: Palette, hint: 'Theme, glass and motion',
                docs: 'web/frontend', keywords: 'theme dark light glass motion animation',
            },
        ],
    },
];

export const SETTINGS_SECTIONS = SETTINGS_GROUPS.flatMap((group) => group.sections);

export const BRAND_ICON = BrainCircuit;
