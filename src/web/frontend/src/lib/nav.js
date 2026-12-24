import {
    Activity, AudioLines, Blocks, BookUser, BrainCircuit, Brain, Clapperboard, Coins, Cpu, Ear, Eye, Gamepad2, Gauge, Globe, HeartHandshake,
    KeyRound, ListChecks, Lock, MessageCircle, MessageSquare, MonitorPlay, Moon, Palette, Radio, ScrollText, Send, Smile, Sparkles,
    Timer, Tv, Users, Video, Volume2, Wrench, CirclePlay,
} from 'lucide-react';
import { LINKS, docsPage } from './links.js';
import { t } from '../i18n/index.js';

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
        to: '/dashboard/companion', get label() { return t('nav.companion'); }, icon: MessageSquare, get hint() { return t('nav.seeHerHearHerTalk'); },
        docs: 'skills/speak',
        related: [
            { get label() { return t('nav.herVoice'); }, to: '/dashboard/settings/voice' },
            { get label() { return t('nav.hearing'); }, to: '/dashboard/settings/hearing' },
            { get label() { return t('nav.herBody'); }, to: '/dashboard/settings/stream' },
        ],
    },
    {
        to: '/dashboard/skills', get label() { return t('nav.abilities'); }, icon: Blocks, get hint() { return t('nav.whatSheIsForAnd'); },
        docs: 'skills/overview',
        related: [{ get label() { return t('nav.allSettings'); }, to: '/dashboard/settings' }],
    },
    {
        to: '/dashboard/plan', get label() { return t('common.today'); }, icon: ListChecks, get hint() { return t('nav.todaysObjectives'); },
        docs: 'skills/plan',
        related: [{ get label() { return t('nav.initiative'); }, to: '/dashboard/settings/rhythm' }],
    },
    {
        to: '/dashboard/memory', get label() { return t('common.memory'); }, icon: Users, get hint() { return t('nav.whoSheKnowsAndWhat'); },
        docs: 'skills/memory',
        related: [{ get label() { return t('nav.memorySettings'); }, to: '/dashboard/settings/memory' }],
    },
    {
        to: '/dashboard/dreams', get label() { return t('nav.dreams'); }, icon: Moon, get hint() { return t('nav.whatSheWentOverAnd'); },
        docs: 'skills/dream',
        related: [{ get label() { return t('nav.dreamingSettings'); }, to: '/dashboard/settings/dream' }],
    },
    {
        to: '/dashboard', end: true, get label() { return t('nav.overview'); }, icon: Gauge, get hint() { return t('nav.everythingAtAGlance'); },
        docs: '', behind: true,
    },
    {
        to: '/dashboard/activity', get label() { return t('nav.activity'); }, icon: Activity, get hint() { return t('nav.whatSheIsPerceivingAnd'); },
        docs: 'architecture#attention', behind: true,
        related: [{ get label() { return t('nav.attentionSettings'); }, to: '/dashboard/settings/attention' }],
    },
    {
        to: '/dashboard/usage', get label() { return t('nav.usage'); }, icon: Coins, get hint() { return t('nav.whatSheSpendsInTokens'); },
        docs: 'performance', behind: true,
        related: [
            { get label() { return t('nav.models'); }, to: '/dashboard/settings/models' },
            { get label() { return t('nav.providerAndKeys'); }, to: '/dashboard/settings/engine' },
        ],
    },
    {
        to: '/dashboard/maintenance', get label() { return t('nav.maintenance'); }, icon: Wrench, get hint() { return t('nav.updatesAndWhetherAnything'); },
        docs: 'updating', behind: true,
        related: [{ get label() { return t('nav.providerAndKeys'); }, to: '/dashboard/settings/engine' }],
    },
];

const ABILITIES = { get label() { return t('nav.turnItOnOrOff'); }, to: '/dashboard/skills' };

export const SETTINGS_GROUPS = [
    {
        get label() { return t('nav.whoSheIs'); },
        sections: [
            {
                id: 'personality', get label() { return t('nav.personality'); }, icon: Sparkles, get hint() { return t('nav.herNameHerPronounsWho'); },
                docs: 'configuration', keywords: 'name character persona soul pronouns identity',
                related: [{ get label() { return t('nav.talkToHer'); }, to: '/dashboard/companion' }],
            },
            {
                id: 'mind', get label() { return t('nav.mind'); }, icon: Brain, get hint() { return t('nav.languageAndTheFilesBehind'); },
                docs: 'languages', keywords: 'language prompt files soul operating manual',
            },
            {
                id: 'memory', get label() { return t('common.memory'); }, icon: BookUser, get hint() { return t('nav.whatSheKeepsAndHow'); },
                docs: 'skills/memory', keywords: 'people diary recall embedding remember',
                related: [{ get label() { return t('nav.whoSheKnows'); }, to: '/dashboard/memory' }],
            },
            {
                id: 'social_memory', get label() { return t('common.people'); }, icon: HeartHandshake, get hint() { return t('nav.knowingWhoIsWhoAnd'); },
                docs: 'skills/social', keywords: 'social cards regulars friends who',
                related: [{ get label() { return t('nav.whoSheKnows'); }, to: '/dashboard/memory' }, ABILITIES],
            },
            {
                id: 'dream', get label() { return t('nav.dreaming'); }, icon: Moon, get hint() { return t('nav.theNightlyConsolidationPass'); },
                docs: 'skills/dream', keywords: 'sleep consolidate night',
                related: [{ get label() { return t('nav.herDreams'); }, to: '/dashboard/dreams' }],
            },
            {
                id: 'affect', get label() { return t('nav.mood'); }, icon: Smile, get hint() { return t('nav.whetherWhatHappensToHer'); },
                docs: 'architecture#mood', keywords: 'emotion affect feelings',
            },
        ],
    },
    {
        get label() { return t('nav.howSheThinks'); },
        sections: [
            {
                id: 'engine', get label() { return t('nav.provider'); }, icon: KeyRound, get hint() { return t('nav.keysAndTheDefaultModel'); },
                docs: 'modules/llm', keywords: 'api key openrouter openai groq google claude anthropic local ollama llm',
                related: [
                    { get label() { return t('nav.checkEverythingWorks'); }, to: '/dashboard/maintenance' },
                    { get label() { return t('nav.whatSheCosts'); }, to: '/dashboard/usage' },
                ],
            },
            {
                id: 'models', get label() { return t('nav.models'); }, icon: Cpu, get hint() { return t('nav.whichModelsThinkForHer'); },
                docs: 'modules/llm', keywords: 'llm role pool fallback speed',
                related: [{ get label() { return t('nav.whatSheCosts'); }, to: '/dashboard/usage' }],
            },
            {
                id: 'consciousness', get label() { return t('nav.window'); }, icon: ScrollText, get hint() { return t('nav.theSlidingWindowAndThe'); },
                docs: 'architecture#the-sliding-window', keywords: 'context window handoff consciousness tokens',
            },
            {
                id: 'attention', get label() { return t('nav.attention'); }, icon: Eye, get hint() { return t('nav.whatWakesHerAndWhat'); },
                docs: 'architecture#attention', keywords: 'gate salience ignore wake',
                related: [{ get label() { return t('nav.whatReachedHer'); }, to: '/dashboard/activity' }],
            },
            {
                id: 'rhythm', get label() { return t('nav.initiative'); }, icon: Timer, get hint() { return t('nav.whenSheStartsSomethingHerself'); },
                docs: 'configuration#rhythm', keywords: 'rhythm initiative proactive plan',
                related: [{ get label() { return t('nav.todaysPlan'); }, to: '/dashboard/plan' }],
            },
            {
                id: 'monologue', get label() { return t('nav.idleThoughts'); }, icon: Radio, get hint() { return t('nav.whatSheSaysIntoA'); },
                docs: 'skills/monologue', keywords: 'monologue silence quiet topics talk alone idle',
                related: [ABILITIES],
            },
        ],
    },
    {
        get label() { return t('nav.voiceAndStage'); },
        sections: [
            {
                id: 'speak', get label() { return t('nav.whenSheTalks'); }, icon: Volume2, get hint() { return t('nav.whetherSheTalksOutLoud'); },
                docs: 'skills/speak', keywords: 'speak aloud talk out loud calls',
                related: [ABILITIES],
            },
            {
                id: 'voice', get label() { return t('common.voice'); }, icon: AudioLines, get hint() { return t('nav.howSheSoundsAndWhere'); },
                docs: 'modules/tts', keywords: 'tts edge supertonic kokoro piper elevenlabs cartesia deepgram gemini orpheus pitch speed effects preset blend pronunciation backup speakers audio output device',
                related: [{ get label() { return t('nav.hearHer'); }, to: '/dashboard/companion' }],
            },
            {
                id: 'hearing', get label() { return t('nav.hearing'); }, icon: Ear, get hint() { return t('nav.howSpeechBecomesText'); },
                docs: 'modules/stt', keywords: 'stt microphone whisper parakeet sensevoice deepgram scribe voxtral transcription mic names vocabulary backup',
                related: [{ get label() { return t('nav.tryTheMicrophone'); }, to: '/dashboard/companion' }],
            },
            {
                id: 'tune', get label() { return t('nav.fitToThisPc'); }, icon: Gauge, get hint() { return t('nav.whichVoiceAndEarsThis'); },
                docs: 'modules/tts#fit-to-this-pc', keywords: 'benchmark speed test fast slow performance cpu latency recommend best tune',
            },
            {
                id: 'stream', get label() { return t('nav.stream'); }, icon: Video, get hint() { return t('nav.obsTheAvatarAndThe'); },
                docs: 'modules/avatar', keywords: 'obs avatar vrm pngtuber vtube studio body caption bubble overlay',
                related: [
                    { get label() { return t('nav.theObsLink'); }, to: '/dashboard/settings/access' },
                    { get label() { return t('nav.settingUpObs'); }, href: docsPage('modules/obs') },
                ],
            },
        ],
    },
    {
        get label() { return t('nav.whereSheGoes'); },
        sections: [
            {
                id: 'discord', label: 'Discord', icon: MessageCircle, get hint() { return t('nav.voiceDmsAndWhoShe'); },
                docs: 'skills/discord', keywords: 'bot token server channel voice call',
                related: [ABILITIES],
            },
            {
                id: 'telegram', label: 'Telegram', icon: Send, get hint() { return t('nav.groupsDmsPhotosAndVoice'); },
                docs: 'skills/telegram', keywords: 'bot token chat',
                related: [ABILITIES],
            },
            {
                id: 'twitch', label: 'Twitch', icon: Tv, get hint() { return t('nav.chatRaidsAndSubs'); },
                docs: 'skills/twitch', keywords: 'stream chat oauth raid sub',
                related: [ABILITIES],
            },
            {
                id: 'youtube', label: 'YouTube', icon: CirclePlay, get hint() { return t('nav.liveChatSuperChatsAnd'); },
                docs: 'skills/youtube', keywords: 'stream chat super chat member raid google live',
                related: [ABILITIES],
            },
            {
                id: 'world', label: 'Minecraft', icon: Gamepad2, get hint() { return t('nav.herBodyOnTheServer'); },
                docs: 'skills/minecraft', keywords: 'game mod beacraft modrinth fabric neoforge forge console server',
                related: [
                    { get label() { return t('nav.getTheModLatest'); }, href: LINKS.modLatest },
                    ABILITIES,
                ],
            },
            {
                id: 'screen', get label() { return t('nav.screen'); }, icon: MonitorPlay, get hint() { return t('nav.watchingWhileYouPlayOr'); },
                docs: 'skills/screen', keywords: 'watch see vision eyes monitor desktop capture obs comment',
                related: [ABILITIES],
            },
            {
                id: 'director', get label() { return t('nav.director'); }, icon: Clapperboard, get hint() { return t('nav.scenesPollsPredictionsAnd'); },
                docs: 'skills/director', keywords: 'obs scene poll prediction payout confirm clip twitch stream replay buffer highlight',
                related: [ABILITIES],
            },
            {
                id: 'donations', get label() { return t('common.donations'); }, icon: Coins, get hint() { return t('nav.theWebhookThatTellsHer'); },
                docs: 'skills/donations', keywords: 'webhook tip money kofi streamlabs',
                related: [ABILITIES],
            },
            {
                id: 'web', get label() { return t('nav.web'); }, icon: Globe, get hint() { return t('nav.searchAndPagesSheMay'); },
                docs: 'skills/web', keywords: 'internet search browse pages',
                related: [ABILITIES],
            },
        ],
    },
    {
        get label() { return t('nav.thisDashboard'); },
        sections: [
            {
                id: 'access', get label() { return t('nav.access'); }, icon: Lock, get hint() { return t('nav.passwordSigningOutAndThe'); },
                docs: 'security/online', keywords: 'password sign in login logout obs link stage key security',
            },
            {
                id: 'appearance', get label() { return t('nav.appearance'); }, icon: Palette, get hint() { return t('nav.themeGlassAndMotion'); },
                docs: 'web/frontend', keywords: 'theme dark light glass motion animation',
            },
        ],
    },
];

export const SETTINGS_SECTIONS = SETTINGS_GROUPS.flatMap((group) => group.sections);

export const BRAND_ICON = BrainCircuit;
