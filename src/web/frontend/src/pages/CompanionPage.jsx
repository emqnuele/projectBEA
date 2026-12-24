import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ListChecks, MessageSquarePlus, PanelRightClose, PanelRightOpen } from 'lucide-react';
import { api } from '../api';
import { cn } from '../lib/cn';
import { openers } from '../lib/welcome';
import { useBrain } from '../state/BrainProvider';
import { useDialog } from '../state/DialogProvider';
import { useToast } from '../state/ToastProvider';
import { useVoice } from '../state/VoiceProvider';
import { Glass } from '../components/glass/Glass';
import { Button, IconButton } from '../components/ui/controls';
import Composer from '../companion/Composer';
import Checklist from '../companion/Checklist';
import Room from '../companion/Room';
import Transcript from '../companion/Transcript';
import { isPageKey } from '../companion/keys';
import { presenceOf } from '../companion/presence';
import { useEars } from '../companion/useEars';
import { useMic } from '../companion/useMic';
import { useStageConfig } from '../companion/useStageConfig';
import { useTalk } from '../companion/useTalk';
import { placeWork, workOf } from '../companion/work';

/** Whether the machine the engine runs on has anything to play through. */
function useNoSpeakers() {
    const [none, setNone] = useState(false);
    useEffect(() => {
        let current = true;
        api.audioDevices()
            .then((devices) => { if (current) setNone(Array.isArray(devices) && devices.length === 0); })
            .catch(() => {});
        return () => { current = false; };
    }, []);
    return none;
}

export default function CompanionPage() {
    const {
        name, status, connection, events, isSpeaking, isSleeping, isDozing, interrupt, toggleSleep, overview, refreshOverview,
    } = useBrain();
    const voice = useVoice();
    const toast = useToast();
    const dialog = useDialog();
    const { items, loaded, waiting, send, sendTake } = useTalk();
    const noSpeakers = useNoSpeakers();
    const [stage, refreshStage] = useStageConfig();
    const [checklistShown, setChecklist] = useState(false);
    const work = useMemo(() => placeWork(items, workOf(events)), [items, events]);

    const [text, setText] = useState('');
    const [conversationShown, setConversationShown] = useState(true);
    const [typing, setTyping] = useState(false);
    const field = useRef(null);

    const speaking = isSpeaking || voice.playing;
    const stop = useCallback(
        () => interrupt().catch((e) => toast.error(`Could not stop ${name}`, e.message)),
        [interrupt, toast, name],
    );
    const mic = useMic({ onTake: sendTake, speaking, onInterrupt: stop });

    const presence = presenceOf({
        offline: connection === 'offline',
        asleep: isSleeping,
        hearing: mic.hearing,
        speaking,
        thinking: waiting,
        handsFree: mic.handsFree,
    });

    const voiceOff = status?.voice?.output === 'none';
    const inCall = status?.voice?.output === 'call';
    const { hearing, preparing } = useEars(name);

    // nobody would hear her there: this page is the only place left, and a click is what a browser waits for
    const { claim, supported, status: voiceStatus } = voice;
    const hearHere = noSpeakers && supported && voiceStatus === 'off' && !inCall && !voiceOff;
    const say = useCallback((message) => {
        if (hearHere) claim().catch(() => { /* she answers in writing all the same */ });
        return send(message);
    }, [hearHere, claim, send]);

    const submit = () => {
        const message = text.trim();
        if (!message) return;
        setText('');
        say(message);
    };

    const { press, release, cancel, blocked, handsFree } = mic;
    useEffect(() => {
        const down = (event) => {
            if (event.key === 'Escape' && speaking && !event.defaultPrevented) stop();
            if (event.code !== 'Space' || blocked || handsFree || !isPageKey(event.target)) return;
            event.preventDefault();
            if (!event.repeat) hearing(press);
        };
        const up = (event) => {
            if (event.code === 'Space' && isPageKey(event.target)) release();
        };
        window.addEventListener('keydown', down);
        window.addEventListener('keyup', up);
        // a window that loses focus never hears the key come back up
        window.addEventListener('blur', cancel);
        return () => {
            window.removeEventListener('keydown', down);
            window.removeEventListener('keyup', up);
            window.removeEventListener('blur', cancel);
        };
    }, [press, release, cancel, blocked, handsFree, speaking, stop, hearing]);

    const newConversation = async () => {
        const ok = await dialog.confirm({
            title: 'Start a new conversation?',
            message: `The current one is saved and closed. ${name} keeps what was learned from it.`,
            confirmLabel: 'Start new',
        });
        if (!ok) return;
        try {
            await api.createSession();
            await refreshOverview();
        } catch (e) {
            toast.error('Could not start a conversation', e.message);
        }
    };

    // under an empty conversation it scrolls with the way in; over a running one it is pinned
    const checks = (
        <Checklist
            name={name} items={items} blocked={mic.blocked} companionBody={stage?.companion_body} voiceOff={voiceOff}
            className={items.length > 0 ? 'max-h-[55%] shrink overflow-y-auto border-b px-4' : 'border-t'}
        />
    );

    return (
        <div className="flex h-full flex-col gap-2.5 lg:flex-row">
            <Room
                name={name}
                presence={presence}
                voice={voice}
                voiceOff={voiceOff}
                onClaim={() => voice.claim().catch((e) => toast.error('Could not start audio', e.message))}
                compact={typing && conversationShown}
                config={stage}
                onBodyChanged={refreshStage}
                className={cn(
                    'shrink-0 transition-[height] duration-300 lg:h-full lg:min-w-0 lg:flex-1',
                    !conversationShown ? 'flex-1' : typing ? 'h-28' : 'h-[40dvh] max-lg:[@media(max-height:700px)]:h-[30dvh]',
                )}
            />

            <Glass
                quiet
                className={cn(
                    'flex min-h-0 flex-col overflow-hidden rounded-b4',
                    conversationShown ? 'flex-1 lg:w-[26rem] lg:flex-none xl:w-[30rem]' : 'shrink-0 lg:max-w-xs lg:self-start',
                )}
            >
                <header className="flex shrink-0 items-center gap-2 border-b border-line py-1.5 pl-4 pr-2">
                    <h2 className="min-w-0 flex-1 truncate text-[13px] font-semibold">
                        {overview?.session?.title || 'This conversation'}
                    </h2>
                    <IconButton
                        label={`Check what ${name} needs`}
                        aria-pressed={checklistShown}
                        onClick={() => { setChecklist(!checklistShown); setConversationShown(true); }}
                    >
                        <ListChecks size={16} />
                    </IconButton>
                    <IconButton label="New conversation" onClick={newConversation}>
                        <MessageSquarePlus size={16} />
                    </IconButton>
                    <IconButton
                        label={conversationShown ? `Just ${name}: hide the conversation` : 'Show the conversation'}
                        aria-pressed={!conversationShown}
                        onClick={() => setConversationShown((v) => !v)}
                    >
                        {conversationShown ? <PanelRightClose size={16} /> : <PanelRightOpen size={16} />}
                    </IconButton>
                </header>

                {isSleeping && (
                    <Notice>
                        <span className="flex-1">{isDozing ? `${name} is dozing. Write to her and she wakes up.` : `${name} is asleep and will not answer.`}</span>
                        <Button size="sm" variant="outline" onClick={() => toggleSleep().catch((e) => toast.error(`Could not wake ${name}`, e.message))}>
                            Wake {name}
                        </Button>
                    </Notice>
                )}
                {inCall && <Notice>{name} is in a Discord call, so you hear {name} there.</Notice>}
                {preparing && <Notice>{name} is learning to hear you. It takes a few minutes, once. You can write meanwhile.</Notice>}
                {status?.can_think === false && (
                    <Notice>
                        <span className="flex-1">{name} cannot answer yet: there is no key for a model to think with.</span>
                        <Link to="/welcome" className="shrink-0 rounded-b1 bg-text px-3 py-1.5 font-semibold text-bg">Give her one</Link>
                    </Notice>
                )}

                {conversationShown && (
                    <>
                        {checklistShown && items.length > 0 && checks}
                        <Transcript
                            items={items}
                            loaded={loaded}
                            name={name}
                            thinking={waiting}
                            work={work}
                            onOpener={say}
                            openers={openers(overview?.engine?.language, overview?.memory?.memories)}
                            below={checklistShown ? checks : null}
                            onRetry={say}
                        />
                        <Composer
                            value={text}
                            onChange={setText}
                            onSend={submit}
                            name={name}
                            textareaRef={field}
                            mic={mic}
                            hearing={hearing}
                            speaking={speaking}
                            onStop={stop}
                            onFocusChange={setTyping}
                        />
                        <p className="hidden px-4 pb-2 text-[11px] text-faint lg:block">
                            Enter sends, Shift and Enter starts a line, Escape stops {name}.{' '}
                            <Link to="/dashboard/settings/hearing" className="underline underline-offset-2">Microphone trouble?</Link>
                        </p>
                    </>
                )}
            </Glass>
        </div>
    );
}

function Notice({ children }) {
    return (
        <div role="status" className="flex shrink-0 items-center gap-2 border-b border-line bg-fill px-4 py-2 text-[12px] text-dim">
            {children}
        </div>
    );
}
