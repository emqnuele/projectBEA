import React from 'react';
import { Check, Plus, X } from 'lucide-react';
import { cn } from '../../lib/cn';
import { engineTraits } from '../../lib/voice';
import { Button, IconButton } from '../../components/ui/controls';
import { Field, StoredSecret, TextInput } from '../../components/ui/fields';
import { SecretState } from './parts';
import { t } from '../../i18n/index.js';

// What choosing an engine looks like, whether it is the one she speaks with or
// the one she hears with.

// where a key is made, for the services that sell one
const KEY_PAGES = {
    elevenlabs: 'https://elevenlabs.io/app/settings/api-keys',
    cartesia: 'https://play.cartesia.ai/keys',
    deepgram: 'https://console.deepgram.com',
    openai: 'https://platform.openai.com/api-keys',
    mistral: 'https://console.mistral.ai/api-keys',
    groq: 'https://console.groq.com/keys',
    openrouter: 'https://openrouter.ai/keys',
    gemini: 'https://aistudio.google.com/apikey',
};

/** The engines there are, as cards: what each is good at, and what choosing it costs. */
export function EngineCards({ icon, title, note, engines, value, onChange, traits = engineTraits }) {
    if (!engines.length) return null;
    const Icon = icon;
    return (
        <section>
            <p className="mb-2 flex items-baseline gap-1.5 text-[11px] text-faint">
                <Icon size={12} className="self-center" />
                <span className="font-semibold text-dim">{title}</span>
                {note}
            </p>
            <div className="grid gap-2 sm:grid-cols-2">
                {engines.map((engine) => {
                    const active = engine.id === value;
                    return (
                        <button
                            key={engine.id}
                            type="button"
                            onClick={() => onChange(engine.id)}
                            aria-pressed={active}
                            className={cn(
                                'flex h-full flex-col items-stretch rounded-b2 border p-3 text-left',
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
                                    {engine.label}
                                </span>
                                {active && <Check size={13} className="ml-auto shrink-0" style={{ color: 'var(--vital)' }} />}
                            </span>
                            <span className="mt-1 block text-[11px] leading-snug text-faint">{engine.blurb}</span>
                            <span className="mt-auto pt-2 text-[10px] leading-snug text-dim">
                                {traits(engine).join(' · ')}
                            </span>
                        </button>
                    );
                })}
            </div>
        </section>
    );
}

/** Where the engine is, and what lets her in. */
export function EngineAccess({ engine, config, update, secrets, urlPlaceholder }) {
    // an address that is a secret too (a private endpoint) is stored like one
    const urlIsSecret = engine.url_field && engine.url_field in secrets;
    return (
        <>
            {engine.url_field && (urlIsSecret ? (
                <Field label={t('settingsEngines.endpoint')} action={<SecretState configured={secrets[engine.url_field]} />}>
                    <StoredSecret
                        value={config[engine.url_field]} stored={secrets[engine.url_field]} placeholder="https://…"
                        onChange={(next) => update(engine.url_field, next)}
                    />
                </Field>
            ) : (
                <Field label={t('settingsEngines.baseUrl')} help={t('settingsEngines.upToAndIncludingV1')}>
                    <TextInput
                        value={config[engine.url_field] || ''} placeholder={urlPlaceholder} className="font-mono"
                        onChange={(e) => update(engine.url_field, e.target.value)}
                    />
                </Field>
            ))}

            {engine.key_field && (
                <Field
                    label={engine.needs_key ? t('settingsEngines.apiKey') : t('settingsEngines.apiKeyOptional')}
                    action={<SecretState configured={secrets[engine.key_field]} envHint={t('settingsEngines.savedToEnv')} />}
                    help={KEY_PAGES[engine.id] && (
                        <a href={KEY_PAGES[engine.id]} target="_blank" rel="noreferrer" className="underline hover:text-text">
                            {t('settingsEngines.getAKey')}
                        </a>
                    )}
                >
                    <StoredSecret
                        value={config[engine.key_field]} stored={secrets[engine.key_field]}
                        onChange={(next) => update(engine.key_field, next)}
                    />
                </Field>
            )}
        </>
    );
}

/** Pairs of words, one per line: what is on the left becomes what is on the right. */
export function PairRows({ rows, onChange, left, right, between, add }) {
    const edit = (index, patch) => onChange(rows.map((row, i) => (i === index ? { ...row, ...patch } : row)));
    return (
        <>
            {rows.length > 0 && (
                <ul className="space-y-2">
                    {rows.map((row, index) => (
                        // the row is its place in the list: its words change while they are typed
                        <li key={index} className="flex items-center gap-2">
                            <TextInput aria-label={left.label} placeholder={left.example} value={row.from}
                                onChange={(e) => edit(index, { from: e.target.value.replace('=', '') })} />
                            <span className="shrink-0 text-[11px] text-faint">{between}</span>
                            <TextInput aria-label={right.label} placeholder={right.example} value={row.to}
                                onChange={(e) => edit(index, { to: e.target.value })} />
                            <IconButton size="sm" label={t('settingsEngines.remove')} onClick={() => onChange(rows.filter((_, i) => i !== index))}>
                                <X size={13} />
                            </IconButton>
                        </li>
                    ))}
                </ul>
            )}
            <Button size="sm" variant="ghost" onClick={() => onChange([...rows, { from: '', to: '' }])}>
                <Plus size={13} /> {add}
            </Button>
        </>
    );
}
