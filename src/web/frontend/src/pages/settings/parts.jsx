import React, { useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { Check, Copy, Eye, EyeOff, X } from 'lucide-react';
import { cn } from '../../lib/cn';
import { Glass } from '../../components/glass/Glass';
import { Button } from '../../components/ui/controls';
import { Field, Select, TextInput } from '../../components/ui/fields';
import { chosenDevice, deviceChoices, deviceFor, latencyNote } from '../../lib/audioDevices';
import { useToast } from '../../state/ToastProvider';

export function Group({ title, description, children, className }) {
    return (
        <Glass quiet className={cn('mb-2.5 rounded-b3 p-4 sm:p-5', className)}>
            {(title || description) && (
                <div className="mb-4">
                    {title && <h2 className="font-display text-[13px] font-semibold text-text">{title}</h2>}
                    {description && <p className="mt-1 text-[11px] leading-snug text-faint">{description}</p>}
                </div>
            )}
            <div className="space-y-4">{children}</div>
        </Glass>
    );
}

/** Choosing a provider is choosing a trade-off, so each card says what it costs. */
export function ProviderChoice({ value, onChange, options, columns = 2 }) {
    return (
        <div className={cn('grid gap-2.5', columns === 3 ? 'sm:grid-cols-3' : 'sm:grid-cols-2')}>
            {options.map((option) => {
                const active = option.id === value;
                return (
                    <button
                        key={option.id}
                        type="button"
                        onClick={() => onChange(option.id)}
                        aria-pressed={active}
                        className={cn(
                            // a button centres its content by default: with one blurb a
                            // line longer than its neighbours, every title sat lower
                            'relative flex h-full flex-col items-stretch justify-start rounded-b2 border p-3 text-left',
                            'transition-[background-color,border-color,box-shadow,transform] duration-150 ease-out active:scale-[0.99] active:duration-75',
                            active ? 'border-transparent' : 'border-line hover:border-line-strong',
                        )}
                        style={active ? {
                            background: 'var(--vital-soft)',
                            boxShadow: 'inset 0 0 0 1px color-mix(in srgb, var(--vital) 45%, transparent)',
                        } : undefined}
                    >
                        <span className="flex items-center gap-2">
                            <span className={cn('text-[13px] font-semibold', active ? 'text-text' : 'text-dim')}>
                                {option.label}
                            </span>
                            {active && (
                                <Check size={13} className="ml-auto shrink-0" style={{ color: 'var(--vital)' }} />
                            )}
                        </span>
                        <span className="mt-1 block text-[11px] leading-snug text-faint">{option.blurb}</span>
                    </button>
                );
            })}
        </div>
    );
}

/** A secret is either set or not — the value never comes back from the server. */
export function SecretState({ configured, envHint }) {
    return (
        <span className="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider">
            <span
                className="h-1.5 w-1.5 rounded-full"
                style={{ background: configured ? 'var(--flux-act)' : 'var(--flux-err)' }}
            />
            <span style={{ color: configured ? 'var(--flux-act)' : 'var(--flux-err)' }}>
                {configured ? 'set' : 'missing'}
            </span>
            {envHint && <span className="text-faint">· {envHint}</span>}
        </span>
    );
}

/** Does this actually work? A settings page that cannot answer that is a form. */
export function TestButton({ label, run }) {
    const [result, setResult] = useState(null);
    const [busy, setBusy] = useState(false);
    const toast = useToast();

    const probe = async () => {
        setBusy(true);
        setResult(null);
        try {
            const outcome = await run();
            setResult(outcome);
        } catch (e) {
            toast.error('The test could not run', e.message);
        } finally {
            setBusy(false);
        }
    };

    return (
        <div className="flex flex-wrap items-center gap-3">
            <Button size="sm" variant="outline" onClick={probe} loading={busy}>{label}</Button>
            <AnimatePresence>
                {result && (
                    <motion.span
                        initial={{ opacity: 0, x: -6 }}
                        animate={{ opacity: 1, x: 0 }}
                        exit={{ opacity: 0 }}
                        className="flex min-w-0 items-center gap-2 text-[11px]"
                        style={{ color: result.ok ? 'var(--flux-act)' : 'var(--flux-err)' }}
                    >
                        {result.ok ? <Check size={12} /> : <X size={12} />}
                        <span className="truncate">{result.message}</span>
                    </motion.span>
                )}
            </AnimatePresence>
        </div>
    );
}

/** A value you are meant to paste somewhere else, with one click to take it. */
export function CopyField({ value, masked, help }) {
    const toast = useToast();
    const [revealed, setRevealed] = useState(false);
    const shown = masked && !revealed ? masked : value;
    const copy = async () => {
        try {
            await navigator.clipboard.writeText(value);
            toast.success('Copied');
        } catch {
            // a browser that refuses the clipboard still lets you select the text
            // selecting by hand needs the real thing on screen
            setRevealed(true);
            toast.error('Could not copy', 'Select the address and copy it by hand.');
        }
    };
    return (
        <div>
            <div className="flex items-center gap-2 rounded-b2 border border-line bg-fill px-3 py-2">
                <code className="flex-1 truncate font-mono text-[12px] text-text">{shown}</code>
                {masked && (
                    <Button
                        variant="ghost" size="sm" onClick={() => setRevealed((v) => !v)}
                        aria-label={revealed ? 'Hide' : 'Show'}
                    >
                        {revealed ? <EyeOff size={13} /> : <Eye size={13} />}
                    </Button>
                )}
                <Button variant="ghost" size="sm" onClick={copy} aria-label="Copy">
                    <Copy size={13} />
                </Button>
            </div>
            {help && <p className="mt-1.5 text-[11px] leading-snug text-faint">{help}</p>}
        </div>
    );
}

export function OutputDevice({ config, update, devices }) {
    const choices = deviceChoices(devices);
    const chosen = chosenDevice(config, devices);
    const landing = deviceFor(chosen, choices);
    const fallback = choices.find((device) => device.default);
    // stored by name: a position moves whenever something is plugged in
    const choose = (name) => {
        update('audio_device', name);
        update('audio_device_id', null);
    };
    const missing = chosen && !landing;
    return (
        <Field
            label="Output device"
            help={missing
                ? `${chosen} is not plugged in right now: she speaks on the system default until it is.`
                : latencyNote(landing)}
        >
            {choices.length > 0 ? (
                <Select value={chosen} onChange={(e) => choose(e.target.value)}>
                    <option value="">
                        System default{fallback ? ` (${fallback.name})` : ''}
                    </option>
                    {missing && <option value={chosen}>{chosen} (not plugged in)</option>}
                    {choices.map((device) => (
                        <option key={device.name} value={device.name}>{device.name}</option>
                    ))}
                </Select>
            ) : (
                <TextInput
                    value={config.audio_device ?? ''}
                    placeholder="System default"
                    onChange={(e) => choose(e.target.value)}
                />
            )}
        </Field>
    );
}

/** The player's three dials, folded away: the defaults are right for almost everyone. */
export function AudioTuning({ config, update }) {
    // an emptied field keeps the value it had rather than saving a zero nobody typed
    const set = (key, parse) => (e) => {
        const value = parse(e.target.value);
        if (Number.isFinite(value)) update(key, value);
    };
    return (
        <details className="group mt-2.5">
            <summary className="cursor-pointer list-none px-1 text-[11px] font-semibold uppercase tracking-wider text-faint transition-colors hover:text-dim">
                Advanced — 3 more
            </summary>
            <div className="mt-2.5 grid gap-3 sm:grid-cols-3">
                <Field
                    label="Written ahead (ms)"
                    help="How much of her voice waits in the device. Less stops her sooner when she is talked over; the device's own buffer can be smaller. At least 20."
                >
                    <TextInput
                        type="number" min="20" step="10"
                        value={config.audio_buffer_ms ?? 100}
                        onChange={set('audio_buffer_ms', (v) => parseInt(v, 10))}
                    />
                </Field>
                <Field
                    label="Asked latency (s)"
                    help="0 is the quickest to the speaker. Raise it (0.1) only if her voice breaks up on a busy machine: it makes the first sound later."
                >
                    <TextInput
                        type="number" min="0" step="0.05"
                        value={config.audio_latency_s ?? 0}
                        onChange={set('audio_latency_s', parseFloat)}
                    />
                </Field>
                <Field
                    label="Let go after (s)"
                    help="Seconds of silence before the sound card is released. 0 keeps it open."
                >
                    <TextInput
                        type="number" min="0" step="5"
                        value={config.audio_idle_close_s ?? 30}
                        onChange={set('audio_idle_close_s', parseFloat)}
                    />
                </Field>
            </div>
        </details>
    );
}
