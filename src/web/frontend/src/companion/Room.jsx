import React from 'react';
import { Link } from 'react-router-dom';
import { Headphones, Volume2, VolumeX } from 'lucide-react';
import { API_BASE } from '../api';
import { cn } from '../lib/cn';
import { Button, IconButton } from '../components/ui/controls';
import BodyPicker from './BodyPicker';
import { STAGE_FRAME } from '../lib/stageFrame';
import { t } from '../i18n/index.js';
import { Rich } from '../i18n/Rich';


/** Where she is: her body, the light she is in, and the controls for hearing her. */
export default function Room({ name, presence, voice, voiceOff, onClaim, compact, className, config, onBodyChanged }) {
    const body = config?.companion_body;

    return (
        <section aria-label={`${name}, ${presence.line}`} className={cn('relative isolate flex flex-col overflow-hidden rounded-b4 border border-line bg-sunken/55', className)}>
            {/* the one lit thing on the screen: it comes up when she listens, thinks and talks */}
            <div
                aria-hidden="true"
                className={cn(
                    'pointer-events-none absolute inset-0 -z-10 transition-opacity duration-700',
                    (presence.key === 'thinking' || presence.key === 'hearing') && 'animate-[bea-breathe_2.4s_ease-in-out_infinite]',
                )}
                style={{
                    opacity: presence.light,
                    background:
                        'radial-gradient(120% 70% at 50% 112%, color-mix(in oklab, var(--accent) 55%, transparent) 0%, transparent 62%),'
                        + 'radial-gradient(60% 45% at 50% 38%, color-mix(in oklab, var(--accent) 16%, transparent) 0%, transparent 70%)',
                }}
            />

            <div className="relative min-h-0 flex-1">
                {body && body !== 'none' && (
                    <iframe
                        key={body}
                        title={t('room.sAvatar', { name })}
                        src={`${API_BASE}/stage?view=companion`}
                        className="absolute inset-0 h-full w-full border-0"
                        style={STAGE_FRAME}
                    />
                )}
                {body === 'none' && !compact && <BodyPicker name={name} config={config} onChanged={onBodyChanged} />}

                <header className="pointer-events-none absolute inset-x-0 top-0 p-4 sm:p-6 sideways:max-lg:p-4!">
                    <h1 className="font-display text-2xl font-extrabold leading-none text-text sm:text-4xl sideways:max-lg:text-2xl!">{name}</h1>
                    <p aria-live="polite" className="mt-1.5 text-[13px] text-dim">{presence.line}</p>
                </header>
            </div>

            {/* under her, never over her */}
            <div className={cn('flex shrink-0 items-center justify-center gap-2 border-t border-line p-2.5 sm:p-3', compact && 'max-lg:hidden')}>
                {voiceOff ? (
                    <p className="py-1.5 text-[12px] text-dim">
                        <Rich id="room.answersInWritingHereGive" values={{ name }} tags={{ link: (text) => <Link to="/dashboard/skills" className="underline underline-offset-2">{text}</Link> }} />
                    </p>
                ) : <VoiceControls name={name} voice={voice} onClaim={onClaim} />}
            </div>
        </section>
    );
}

function VoiceControls({ name, voice, onClaim }) {
    if (!voice.supported) {
        return <p className="py-1.5 text-[12px] text-dim">{t('room.thisBrowserCannotPlayS', { name })}</p>;
    }
    if (voice.status === 'here' || voice.status === 'connecting') {
        return (
            <div className="flex items-center gap-1.5">
                <IconButton
                    label={voice.muted ? t('room.unmuteThisWindow') : t('room.muteThisWindow')}
                    aria-pressed={voice.muted}
                    onClick={() => voice.mute(!voice.muted)}
                    className="rounded-full"
                >
                    {voice.muted ? <VolumeX size={16} /> : <Volume2 size={16} />}
                </IconButton>
                <span className="px-1 text-[12px] text-dim">
                    {voice.status === 'connecting' ? t('room.reconnectingVoice') : voice.muted ? t('room.mutedHere') : t('room.heardHere')}
                </span>
                <Button variant="ghost" size="sm" onClick={voice.release} className="rounded-full">
                    {t('room.useTheSpeakers')}
                </Button>
            </div>
        );
    }
    return (
        <div className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1.5 text-center">
            <Button variant="primary" onClick={onClaim} className="rounded-full">
                <Headphones size={16} />
                {voice.status === 'elsewhere' ? t('room.takeItHere') : t('room.hearHerHere')}
            </Button>
            <p className="text-[12px] text-dim">
                {voice.status === 'elsewhere' && t('room.herVoiceLeftThisWindow')}
                {voice.status === 'blocked' && t('room.theBrowserWouldNotStart')}
                {voice.status === 'off' && t('room.herVoiceComesOutOf')}
            </p>
        </div>
    );
}
