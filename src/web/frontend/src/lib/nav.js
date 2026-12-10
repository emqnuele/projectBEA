import {
    Activity, Blocks, BrainCircuit, Coins, Gauge, ListChecks, MessageSquare, Moon, Users, Wrench,
} from 'lucide-react';

export const NAV = [
    { to: '/dashboard', end: true, label: 'Overview', icon: Gauge, hint: 'Everything at a glance' },
    { to: '/dashboard/companion', label: 'Companion', icon: MessageSquare, hint: 'See her, hear her, talk to her' },
    { to: '/dashboard/plan', label: 'Today', icon: ListChecks, hint: "Today's objectives" },
    { to: '/dashboard/activity', label: 'Activity', icon: Activity, hint: 'What she is perceiving and doing' },
    { to: '/dashboard/usage', label: 'Usage', icon: Coins, hint: 'What she spends in tokens, and on what' },
    { to: '/dashboard/memory', label: 'Memory', icon: Users, hint: 'Who she knows and what she remembers' },
    { to: '/dashboard/dreams', label: 'Dreams', icon: Moon, hint: 'What she went over and concluded in her sleep' },
    { to: '/dashboard/skills', label: 'Abilities', icon: Blocks, hint: 'What she is for, and what she is able to do' },
    { to: '/dashboard/maintenance', label: 'Maintenance', icon: Wrench, hint: 'Updates, and whether anything is broken' },
];

export const SETTINGS_GROUPS = [
    {
        label: 'Who she is',
        sections: [
            { id: 'personality', label: 'Personality', hint: 'Her name, her pronouns, who she is' },
            { id: 'mind', label: 'Mind', hint: 'Language, files and idle thoughts' },
            { id: 'memory', label: 'Memory', hint: 'What she keeps and how she finds it' },
            { id: 'dream', label: 'Dreaming', hint: 'The nightly consolidation pass' },
            { id: 'affect', label: 'Mood', hint: 'Whether what happens to her sticks' },
        ],
    },
    {
        label: 'How she thinks',
        sections: [
            { id: 'engine', label: 'Provider', hint: 'Keys and the default model' },
            { id: 'models', label: 'Models', hint: 'Which models think for her, and how fast' },
            { id: 'consciousness', label: 'Window', hint: 'The sliding window and the handoff' },
            { id: 'attention', label: 'Attention', hint: 'What wakes her and what she lets pass' },
            { id: 'rhythm', label: 'Initiative', hint: 'When she starts something herself' },
        ],
    },
    {
        label: 'Voice and stage',
        sections: [
            { id: 'speak', label: 'When she talks', hint: 'Whether she talks out loud, and where' },
            { id: 'voice', label: 'Voice', hint: 'How she sounds and where the audio goes' },
            { id: 'hearing', label: 'Hearing', hint: 'How speech becomes text' },
            { id: 'stream', label: 'Stream', hint: 'OBS, the avatar and the text bubble' },
        ],
    },
    {
        label: 'Where she goes',
        sections: [
            { id: 'discord', label: 'Discord', hint: 'Voice, DMs and who she listens to' },
            { id: 'telegram', label: 'Telegram', hint: 'Groups, DMs, photos and voice notes' },
            { id: 'twitch', label: 'Twitch', hint: 'Chat, raids and subs' },
            { id: 'world', label: 'Minecraft', hint: 'Her body on the server' },
            { id: 'donations', label: 'Donations', hint: 'The webhook that tells her about money' },
            { id: 'web', label: 'Web', hint: 'Search and pages she may read' },
        ],
    },
    {
        label: 'This dashboard',
        sections: [
            { id: 'access', label: 'Access', hint: 'Password, signing out and the OBS link' },
            { id: 'appearance', label: 'Appearance', hint: 'Theme, glass and motion' },
        ],
    },
];

export const SETTINGS_SECTIONS = SETTINGS_GROUPS.flatMap((group) => group.sections);

export const BRAND_ICON = BrainCircuit;
