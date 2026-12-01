import {
    Activity, Blocks, BrainCircuit, Gauge, ListChecks, MessageSquare, Users, Wrench,
} from 'lucide-react';

export const NAV = [
    { to: '/dashboard', end: true, label: 'Overview', icon: Gauge, hint: 'Everything at a glance' },
    { to: '/dashboard/companion', label: 'Companion', icon: MessageSquare, hint: 'See her, hear her, talk to her' },
    { to: '/dashboard/plan', label: 'Today', icon: ListChecks, hint: "The stream's objectives" },
    { to: '/dashboard/activity', label: 'Activity', icon: Activity, hint: 'What she is perceiving and doing' },
    { to: '/dashboard/memory', label: 'Memory', icon: Users, hint: 'Who she knows and what she remembers' },
    { to: '/dashboard/skills', label: 'Abilities', icon: Blocks, hint: 'What she is able to do' },
    { to: '/dashboard/maintenance', label: 'Maintenance', icon: Wrench, hint: 'Updates, and whether anything is broken' },
];

export const SETTINGS_SECTIONS = [
    { id: 'personality', label: 'Personality', hint: 'Her name, her pronouns, who she is' },
    { id: 'mind', label: 'Mind', hint: 'Language, files and idle thoughts' },
    { id: 'consciousness', label: 'Window', hint: 'The sliding window and the handoff' },
    { id: 'memory', label: 'Memory', hint: 'What she keeps and how she finds it' },
    { id: 'dream', label: 'Dreaming', hint: 'The nightly consolidation pass' },
    { id: 'affect', label: 'Mood', hint: 'Whether what happens to her sticks' },
    { id: 'engine', label: 'Provider', hint: 'Keys and the default model' },
    { id: 'models', label: 'Models', hint: 'Which models think for her, and how fast' },
    { id: 'attention', label: 'Attention', hint: 'What wakes her and what she lets pass' },
    { id: 'rhythm', label: 'Initiative', hint: 'When she starts something herself' },
    { id: 'discord', label: 'Discord', hint: 'Voice, DMs and who she listens to' },
    { id: 'telegram', label: 'Telegram', hint: 'Groups, DMs, photos and voice notes' },
    { id: 'twitch', label: 'Twitch', hint: 'Chat, raids and subs' },
    { id: 'voice', label: 'Voice', hint: 'How she sounds and where the audio goes' },
    { id: 'hearing', label: 'Hearing', hint: 'How speech becomes text' },
    { id: 'stream', label: 'Stream', hint: 'OBS, the avatar and the text bubble' },
    { id: 'world', label: 'Minecraft', hint: 'Her body on the server' },
    { id: 'donations', label: 'Donations', hint: 'The webhook that tells her about money' },
    { id: 'web', label: 'Web', hint: 'Search and pages she may read' },
    { id: 'access', label: 'Access', hint: 'Password, signing out and the OBS link' },
    { id: 'appearance', label: 'Appearance', hint: 'Theme, glass and motion' },
];

export const BRAND_ICON = BrainCircuit;
