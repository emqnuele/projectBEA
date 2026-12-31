import React, { useEffect, useRef } from 'react';
import { Mic, Phone, PhoneOff, Send, Square } from 'lucide-react';
import { cn } from '../lib/cn';
import { IconButton, Switch } from '../components/ui/controls';
import { t } from '../i18n/index.js';

const MAX_HEIGHT = 140;

export default function Composer({
    value, onChange, onSend, name, textareaRef, mic, speaking, onStop, onFocusChange, still = '', hearing = (act) => act(),
}) {
    const local = useRef(null);
    const field = textareaRef || local;

    useEffect(() => {
        const node = field.current;
        if (!node) return;
        node.style.height = 'auto';
        node.style.height = `${Math.min(node.scrollHeight, MAX_HEIGHT)}px`;
    }, [value, field]);

    const holding = mic.status !== 'idle';
    const placeholder = still ? still : holding ? t('common.listening')
        : mic.handsFree ? t('composer.handsFreeIsOnJust')
            : t('composer.message', { name });

    return (
        <div data-composer className="shrink-0 border-t border-line p-2.5">
            {mic.handsFree && <Meter volume={mic.volume} hearing={mic.hearing} speaking={speaking} />}

            <div className="flex items-end gap-1.5">
                <IconButton
                    label={mic.blocked || (mic.handsFree ? t('composer.turnHandsFreeOff') : t('composer.handsFreeListenWithoutHolding'))}
                    variant={mic.handsFree ? 'vital' : 'ghost'}
                    size="lg"
                    aria-pressed={mic.handsFree}
                    disabled={Boolean(mic.blocked || still)}
                    onClick={() => hearing(mic.toggleHandsFree)}
                >
                    {mic.handsFree ? <PhoneOff size={18} /> : <Phone size={18} />}
                </IconButton>

                <textarea
                    ref={field}
                    rows={1}
                    disabled={Boolean(still)}
                    value={value}
                    onChange={(e) => onChange(e.target.value)}
                    onFocus={() => onFocusChange?.(true)}
                    onBlur={() => onFocusChange?.(false)}
                    onKeyDown={(e) => {
                        if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); onSend(); }
                    }}
                    placeholder={placeholder}
                    aria-label={t('composer.message', { name })}
                    // 16px on phones stops ios zooming the page when the field takes focus
                    className="min-h-11 flex-1 resize-none rounded-b2 border border-line bg-sunk px-3 py-2.5 text-base leading-snug text-text outline-none placeholder:text-faint disabled:opacity-60 sm:text-[13.5px]"
                />

                {speaking && (
                    <IconButton label={t('composer.stopTalkingEscape', { name })} variant="vital" size="lg" onClick={onStop}>
                        <Square size={14} className="fill-current" />
                    </IconButton>
                )}

                {value.trim() ? (
                    <IconButton label={t('composer.send')} variant="primary" size="lg" onClick={onSend} disabled={Boolean(still)}>
                        <Send size={17} />
                    </IconButton>
                ) : (
                    <IconButton
                        label={mic.blocked || t('composer.holdToTalkOrHold')}
                        variant={holding ? 'danger' : 'primary'}
                        size="lg"
                        disabled={Boolean(mic.blocked || still) || mic.handsFree}
                        onPointerDown={(e) => { const { currentTarget, pointerId } = e; hearing(() => { currentTarget.setPointerCapture(pointerId); mic.press(); }); }}
                        onPointerUp={mic.release}
                        onPointerCancel={mic.cancel}
                        onContextMenu={(e) => e.preventDefault()}
                        onKeyDown={(e) => { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); if (!e.repeat) hearing(mic.press); } }}
                        onKeyUp={(e) => { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); mic.release(); } }}
                        onBlur={mic.release}
                        className={cn('touch-none select-none', holding && 'animate-[bea-pulse_1.2s_ease-in-out_infinite]')}
                    >
                        <Mic size={18} />
                    </IconButton>
                )}
            </div>

            {mic.blocked && <p className="mt-1.5 px-1 text-[12px] text-faint">{mic.blocked}</p>}
            {mic.handsFree && (
                <label className="mt-2 flex items-center gap-2 px-1 text-[12px] text-dim">
                    <Switch checked={mic.talkOver} onChange={mic.setTalkOver} label={t('composer.talkingOverStopsTheLine2', { name })} />
                    {t('composer.talkingOverStopsTheLine', { name })}
                </label>
            )}
        </div>
    );
}

function Meter({ volume, hearing, speaking }) {
    // the detector reports a byte mean over the speech band, so ordinary speech lands around 40-160
    const level = Math.min(1, (volume || 0) / 80);
    const color = speaking ? 'var(--vital)' : hearing ? 'var(--flux-act)' : 'var(--flux-mute)';
    return (
        <div className="mb-2 h-1 overflow-hidden rounded-full bg-fill-2" aria-hidden="true">
            <div className="h-full rounded-full transition-[width] duration-100" style={{ width: `${Math.max(3, level * 100)}%`, background: color }} />
        </div>
    );
}
