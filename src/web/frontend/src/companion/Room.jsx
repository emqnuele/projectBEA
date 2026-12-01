import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Headphones, Volume2, VolumeX } from 'lucide-react';
import { API_BASE, api } from '../api';
import { cn } from '../lib/cn';
import { Button, IconButton } from '../components/ui/controls';

const BODY_EVERY = 10000;

function useStageConfig() {
    const [config, setConfig] = useState(null);
    useEffect(() => {
        let current = true;
        const load = () => api.stageConfig().then((c) => { if (current) setConfig(c); }).catch(() => {});
        load();
        const timer = setInterval(load, BODY_EVERY);
        window.addEventListener('focus', load);
        return () => {
            current = false;
            clearInterval(timer);
            window.removeEventListener('focus', load);
        };
    }, []);
    return config;
}

/** Where she is: her body, the light she is in, and the controls for hearing her. */
export default function Room({ name, presence, voice, onClaim, compact, className }) {
    const config = useStageConfig();
    const body = config?.companion_body;

    return (
        <section aria-label={`${name}, ${presence.line}`} className={cn('relative isolate overflow-hidden rounded-b4 border border-line bg-sunken', className)}>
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

            {body && body !== 'none' && (
                <iframe
                    key={body}
                    title={`${name}'s avatar`}
                    src={`${API_BASE}/stage?view=companion`}
                    className="absolute inset-0 h-full w-full border-0"
                    style={{ background: 'transparent', colorScheme: 'normal' }}
                />
            )}
            {body === 'none' && <NoBody name={name} />}

            <header className="pointer-events-none absolute inset-x-0 top-0 p-4 sm:p-6">
                <h1 className="font-display text-2xl font-extrabold leading-none text-text sm:text-4xl">{name}</h1>
                <p aria-live="polite" className="mt-1.5 text-[13px] text-dim">{presence.line}</p>
            </header>

            <div className={cn('absolute inset-x-0 bottom-0 flex items-center justify-center gap-2 p-3 sm:p-4', compact && 'max-lg:hidden')}>
                <VoiceControls name={name} voice={voice} onClaim={onClaim} />
            </div>
        </section>
    );
}

function NoBody({ name }) {
    return (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-4 px-6 text-center">
            <span className="grid h-24 w-24 place-items-center rounded-full border border-line-strong bg-fill-2 font-display text-4xl font-extrabold text-text">
                {name.slice(0, 1).toUpperCase()}
            </span>
            <p className="max-w-xs text-[13px] leading-relaxed text-dim">
                {name} has no body yet. Give {name} a 3D model or pictures in{' '}
                <Link to="/dashboard/settings/stream" className="font-semibold text-text underline underline-offset-2">
                    Stream settings
                </Link>
                . You can talk either way.
            </p>
        </div>
    );
}

function VoiceControls({ name, voice, onClaim }) {
    if (!voice.supported) {
        return <p className="glass-quiet rounded-full px-3 py-1.5 text-[12px] text-dim">This browser cannot play {name}&apos;s voice.</p>;
    }
    if (voice.status === 'here' || voice.status === 'connecting') {
        return (
            <div className="glass-quiet flex items-center gap-1.5 rounded-full p-1.5">
                <IconButton
                    label={voice.muted ? 'Unmute this window' : 'Mute this window'}
                    aria-pressed={voice.muted}
                    onClick={() => voice.mute(!voice.muted)}
                    className="rounded-full"
                >
                    {voice.muted ? <VolumeX size={16} /> : <Volume2 size={16} />}
                </IconButton>
                <span className="px-1 text-[12px] text-dim">
                    {voice.status === 'connecting' ? 'Reconnecting voice' : voice.muted ? 'Muted here' : 'Heard here'}
                </span>
                <Button variant="ghost" size="sm" onClick={voice.release} className="rounded-full">
                    Use the speakers
                </Button>
            </div>
        );
    }
    return (
        <div className="flex max-w-sm flex-col items-center gap-2 text-center">
            <Button variant="primary" size="lg" onClick={onClaim} className="rounded-full shadow-lg">
                <Headphones size={16} />
                {voice.status === 'elsewhere' ? 'Take it here' : 'Hear her here'}
            </Button>
            <p className="glass-quiet rounded-full px-3 py-1 text-[11px] text-dim">
                {voice.status === 'elsewhere' && 'Her voice left this window.'}
                {voice.status === 'blocked' && 'The browser would not start audio. Click again.'}
                {voice.status === 'off' && "Her voice plays in this window instead of the engine's speakers."}
            </p>
        </div>
    );
}
