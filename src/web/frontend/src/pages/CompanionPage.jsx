import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ListChecks, MessageSquarePlus, PanelRightClose, PanelRightOpen } from 'lucide-react';
import { api, last } from '../api';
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
import { language, t } from '../i18n/index.js';
import { Rich } from '../i18n/Rich';

/** Whether the machine the engine runs on has anything to play through. */
function useNoSpeakers() {
    const [none, setNone] = useState(() => last(() => api.audioDevices())?.length === 0);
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
        () => interrupt().catch((e) => toast.error(t('companion.couldNotStop', { name }), e.message)),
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
            title: t('companion.startANewConversation'),
            message: t('companion.theCurrentOneIsSaved', { name }),
            confirmLabel: t('companion.startNew'),
        });
        if (!ok) return;
        try {
            await api.createSession();
            await refreshOverview();
        } catch (e) {
            toast.error(t('companion.couldNotStartAConversation'), e.message);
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
        <div className="flex h-full flex-col gap-2.5 sideways:flex-row lg:flex-row">
            <Room
                name={name}
                presence={presence}
                voice={voice}
                voiceOff={voiceOff}
                onClaim={() => voice.claim().catch((e) => toast.error(t('companion.couldNotStartAudio'), e.message))}
                compact={typing && conversationShown}
                config={stage}
                onBodyChanged={refreshStage}
                className={cn(
                    'shrink-0 transition-[height] duration-300 lg:h-full lg:min-w-0 lg:flex-1',
                    !conversationShown ? 'flex-1' : cn(
                        typing ? 'h-28' : 'h-[40dvh] max-lg:[@media(max-height:700px)]:h-[30dvh]',
                        // side by side: stacked, a phone on its side has no height for either
                        'sideways:max-lg:h-full! sideways:max-lg:w-2/5',
                    ),
                )}
            />

            <Glass
                quiet
                className={cn(
                    'flex min-h-0 flex-col overflow-hidden rounded-b4',
                    conversationShown ? 'flex-1 lg:w-[26rem] lg:flex-none xl:w-[30rem]' : 'shrink-0 sideways:max-w-xs sideways:self-start lg:max-w-xs lg:self-start',
                )}
            >
                <header className="flex shrink-0 items-center gap-2 border-b border-line py-1.5 pl-4 pr-2">
                    <h2 className="min-w-0 flex-1 truncate text-[13px] font-semibold">
                        {overview?.session?.title || t('companion.thisConversation')}
                    </h2>
                    <IconButton
                        label={t('companion.checkWhatNeeds', { name })}
                        aria-pressed={checklistShown}
                        onClick={() => { setChecklist(!checklistShown); setConversationShown(true); }}
                    >
                        <ListChecks size={16} />
                    </IconButton>
                    <IconButton label={t('common.newConversation')} onClick={newConversation}>
                        <MessageSquarePlus size={16} />
                    </IconButton>
                    <IconButton
                        label={conversationShown ? t('companion.justHideTheConversation', { name }) : t('companion.showTheConversation')}
                        aria-pressed={!conversationShown}
                        onClick={() => setConversationShown((v) => !v)}
                    >
                        {conversationShown ? <PanelRightClose size={16} /> : <PanelRightOpen size={16} />}
                    </IconButton>
                </header>

                {isSleeping && (
                    <Notice>
                        <span className="flex-1">{isDozing ? t('companion.isDozingWriteToHer', { name }) : t('companion.isAsleepAndWillNot', { name })}</span>
                        <Button size="sm" variant="outline" onClick={() => toggleSleep().catch((e) => toast.error(t('companion.couldNotWake', { name }), e.message))}>
                            {t('companion.wake', { name })}
                        </Button>
                    </Notice>
                )}
                {inCall && <Notice>{t('companion.isInADiscordCall', { name })}</Notice>}
                {preparing && <Notice>{t('companion.isLearningToHearYou', { name })}</Notice>}
                {status?.can_think === false && (
                    <Notice>
                        <span className="flex-1">{t('companion.cannotAnswerYetThereIs', { name })}</span>
                        <Link to="/welcome" className="shrink-0 rounded-b1 bg-text px-3 py-1.5 font-semibold text-bg">{t('companion.giveHerOne')}</Link>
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
                            openers={openers(language(), overview?.memory?.memories)}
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
                            <Rich id="companion.enterSendsShiftAndEnter" values={{ name }} tags={{ link: (text) => <Link to="/dashboard/settings/hearing" className="underline underline-offset-2">{text}</Link> }} />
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
