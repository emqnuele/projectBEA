import React, { useEffect, useState } from 'react';
import { Check, Cloud, Cpu, Plus, RefreshCw, X } from 'lucide-react';
import { api } from '../../api';
import { cn } from '../../lib/cn';
import {
    MAX_PARTS, dials, dialsOf, engineTraits, presetOf, readBlend, readPronunciations, shiftShare,
    writeBlend, writePronunciations,
} from '../../lib/voice';
import { Button, IconButton } from '../../components/ui/controls';
import { CheckRow, Field, Select, Slider, StoredSecret, TextInput } from '../../components/ui/fields';
import { AudioTuning, Group, OutputDevice, SecretState, TestButton } from './parts';
import { useVoiceCatalogue } from './useVoiceCatalogue';

// where a key is made, for the services that sell one
const KEY_PAGES = {
    elevenlabs: 'https://elevenlabs.io/app/settings/api-keys',
    cartesia: 'https://play.cartesia.ai/keys',
    deepgram: 'https://console.deepgram.com',
    gemini: 'https://aistudio.google.com/apikey',
};

/**
 * How she sounds: who makes the voice, which one it is, and what makes it hers.
 *
 * Every engine is drawn from what the server says of it, so one added there
 * shows up here with its voices, its key and its knobs.
 */
export function VoiceSection({ config, update, secrets, devices }) {
    const { providers, presets, languages } = useVoiceCatalogue();
    const engine = providers.find((p) => p.id === config.tts_provider);
    const language = config.language || 'auto';
    // an engine with no voice in the language she is set to will be silent
    // every time she answers in it, and the log is the only place that said so
    const mute = engine && !engine.any_language && language !== 'auto' && !engine.languages.includes(language);

    return (
        <>
            <Group title="Engine" description="Who makes the sound. She keeps talking with the one she has until the new one is ready.">
                <EngineCards
                    icon={Cpu} title="On this machine" note="Free, and nothing leaves the room."
                    engines={providers.filter((p) => p.local)}
                    value={config.tts_provider} onChange={(id) => update('tts_provider', id)}
                />
                <EngineCards
                    icon={Cloud} title="Over the internet" note="Nothing to compute here; her words are sent out."
                    engines={providers.filter((p) => !p.local)}
                    value={config.tts_provider} onChange={(id) => update('tts_provider', id)}
                />
                {mute && (
                    <p className="text-[12px] leading-snug" style={{ color: 'var(--flux-err)' }}>
                        {engine.label} has no voice in the language she is set to, so she will be silent whenever she
                        answers in it.
                    </p>
                )}
            </Group>

            {engine && (
                <EnginePanel
                    key={engine.id}
                    engine={engine} language={language} languages={languages}
                    config={config} update={update} secrets={secrets}
                />
            )}

            <StylePanel config={config} update={update} presets={presets} providers={providers} />

            <Group
                title="Where the audio goes"
                description="Point this at the virtual cable OBS is listening to, not at your speakers."
            >
                <OutputDevice config={config} update={update} devices={devices} />
                <AudioTuning config={config} update={update} />
            </Group>
        </>
    );
}

// --- the engines --------------------------------------------------------------

function EngineCards({ icon, title, note, engines, value, onChange }) {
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
                                {engineTraits(engine).join(' · ')}
                            </span>
                        </button>
                    );
                })}
            </div>
        </section>
    );
}

/** The chosen engine: its key, its address, its voice, and whatever else it can be set to. */
function EnginePanel({ engine, language, languages, config, update, secrets }) {
    // an address that is a secret too (a private endpoint) is stored like one
    const urlIsSecret = engine.url_field && engine.url_field in secrets;
    return (
        <Group title={engine.label} description={engine.licence ? `Licence of the voices: ${engine.licence}.` : null}>
            {engine.url_field && (urlIsSecret ? (
                <Field label="Endpoint" action={<SecretState configured={secrets[engine.url_field]} />}>
                    <StoredSecret
                        value={config[engine.url_field]} stored={secrets[engine.url_field]} placeholder="https://…"
                        onChange={(next) => update(engine.url_field, next)}
                    />
                </Field>
            ) : (
                <Field label="Base URL" help="Up to and including /v1.">
                    <TextInput
                        value={config[engine.url_field] || ''} placeholder="http://localhost:8880/v1" className="font-mono"
                        onChange={(e) => update(engine.url_field, e.target.value)}
                    />
                </Field>
            ))}

            {engine.key_field && (
                <Field
                    label={engine.needs_key ? 'API key' : 'API key (optional)'}
                    action={<SecretState configured={secrets[engine.key_field]} envHint="saved to .env" />}
                    help={KEY_PAGES[engine.id] && (
                        <a href={KEY_PAGES[engine.id]} target="_blank" rel="noreferrer" className="underline hover:text-text">
                            Get a key
                        </a>
                    )}
                >
                    <StoredSecret
                        value={config[engine.key_field]} stored={secrets[engine.key_field]}
                        onChange={(next) => update(engine.key_field, next)}
                    />
                </Field>
            )}

            <VoiceChoice
                engine={engine} language={language} languages={languages}
                stored={!engine.key_field || secrets[engine.key_field]}
                value={config[engine.voice_field] || ''} onChange={(next) => update(engine.voice_field, next)}
            />

            <Knobs knobs={engine.knobs} config={config} update={update} />
            <TestButton label="Render a test line" run={api.testTts} />
        </Group>
    );
}

// --- which voice --------------------------------------------------------------

function VoiceChoice({ engine, value, onChange, language, languages, stored }) {
    const [account, setAccount] = useState({ voices: [], error: '', loading: false });

    const ask = async () => {
        setAccount((was) => ({ ...was, loading: true }));
        try {
            setAccount({ ...await api.accountVoices(engine.id), loading: false });
        } catch (e) {
            setAccount({ voices: [], error: e.message, loading: false });
        }
    };
    useEffect(() => {
        if (engine.has_catalogue && stored) ask();
        // asked again only when a key arrives: the list is the account's, not the page's
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [engine.id, stored]);

    const voices = [...engine.voices, ...account.voices];
    const offered = voices.filter((v) => language === 'auto' || engine.any_language
        || v.language === 'auto' || v.language === language);

    if (engine.blends) {
        return <BlendMixer voices={offered} all={voices} value={value} onChange={onChange} languages={languages} />;
    }
    return (
        <Field
            label="Voice"
            help={account.error || (engine.open_catalogue ? 'Pick one, or write the id of any other.' : undefined)}
            action={engine.has_catalogue && stored ? (
                <Button size="sm" variant="ghost" onClick={ask} loading={account.loading}>
                    <RefreshCw size={12} /> Ask again
                </Button>
            ) : null}
        >
            {voices.length > 0 && (
                <Select aria-label="Voice" value={value} onChange={(e) => onChange(e.target.value)}>
                    <VoiceOptions voices={offered} current={value} languages={languages} named={voices} />
                </Select>
            )}
            {engine.open_catalogue && (
                <TextInput
                    aria-label="Voice id" value={value} className="font-mono"
                    placeholder={engine.any_language && !voices.length ? 'the voice id' : 'any other id'}
                    onChange={(e) => onChange(e.target.value)}
                />
            )}
        </Field>
    );
}

// A voice set by hand, or left behind by an engine that no longer lists it,
// has to stay visible: a select that silently drops it shows the wrong voice.
function VoiceOptions({ voices, current, languages, named }) {
    const spoken = [...new Set(voices.map((v) => v.language))];
    const nameOf = (code) => languages.find((l) => l.code === code)?.label || code;
    const option = (v) => (
        <option key={v.id} value={v.id}>{v.about ? `${v.label} · ${v.about}` : v.label}</option>
    );
    return (
        <>
            {!voices.some((v) => v.id === current) && (
                // nothing set shows as nothing set, rather than as the first voice
                <option value={current || ''}>{named?.find((v) => v.id === current)?.label || current || '—'}</option>
            )}
            {spoken.length > 1
                ? spoken.map((code) => (
                    <optgroup key={code} label={code === 'auto' ? 'Every language' : nameOf(code)}>
                        {voices.filter((v) => v.language === code).map(option)}
                    </optgroup>
                ))
                : voices.map(option)}
        </>
    );
}

/** One voice, or up to four poured into one: a voice nobody else has. */
function BlendMixer({ voices, all, value, onChange, languages }) {
    const parts = readBlend(value);
    const shown = parts.length ? parts : [{ id: value, share: 100 }];
    const change = (next) => onChange(writeBlend(next));
    const spare = voices.find((v) => !shown.some((part) => part.id === v.id));
    const mixed = shown.length > 1;
    const add = () => {
        const share = 100 / (shown.length + 1);
        change([...shown.map((part) => ({ ...part, share: part.share * (1 - share / 100) })), { id: spare.id, share }]);
    };

    return (
        <Field
            label="Voice"
            help={mixed
                ? 'The accent is that of the voice there is most of. Voices of the same language blend best.'
                : 'Add a second one and she speaks with a voice that is somewhere between them.'}
        >
            <ul className="space-y-2">
                {shown.map((part, index) => (
                    <li key={part.id || index} className={cn(mixed && 'rounded-b2 border border-line bg-fill p-2')}>
                        <div className="flex items-center gap-2">
                            <Select
                                aria-label={mixed ? `Voice ${index + 1}` : 'Voice'} value={part.id}
                                onChange={(e) => change(shown.map((p, i) => (i === index ? { ...p, id: e.target.value } : p)))}
                            >
                                <VoiceOptions
                                    voices={(voices.length ? voices : all)
                                        .filter((v) => v.id === part.id || !shown.some((p) => p.id === v.id))}
                                    current={part.id} languages={languages} named={all}
                                />
                            </Select>
                            {mixed && (
                                <IconButton size="sm" label="Take this voice out" onClick={() => change(shown.filter((_, i) => i !== index))}>
                                    <X size={13} />
                                </IconButton>
                            )}
                        </div>
                        {mixed && (
                            <Slider
                                className="mt-2 px-1" label="Share" min={1} max={99} step={1} value={Math.round(part.share)}
                                format={(v) => `${v}%`} onChange={(v) => change(shiftShare(shown, index, v))}
                            />
                        )}
                    </li>
                ))}
            </ul>
            {spare && shown.length < MAX_PARTS && (
                <Button size="sm" variant="ghost" onClick={add}><Plus size={13} /> Blend in another voice</Button>
            )}
        </Field>
    );
}

// --- everything else an engine can be set to ------------------------------------

function Knobs({ knobs, config, update }) {
    if (!knobs.length) return null;
    return (
        <div className="grid gap-4 sm:grid-cols-2">
            {knobs.map((knob) => (
                <Knob key={knob.field} knob={knob} value={config[knob.field]} onChange={(v) => update(knob.field, v)} />
            ))}
        </div>
    );
}

function Knob({ knob, value, onChange }) {
    if (knob.kind === 'slider') {
        return (
            <div className="space-y-1.5">
                <Slider
                    label={knob.label} min={knob.min} max={knob.max} step={knob.step}
                    value={Number(value ?? knob.min)} onChange={onChange}
                />
                {knob.help && <p className="text-[11px] leading-snug text-faint">{knob.help}</p>}
            </div>
        );
    }
    return (
        <Field label={knob.label} help={knob.help || undefined}>
            {knob.kind === 'select' ? (
                <Select aria-label={knob.label} value={value || ''} onChange={(e) => onChange(e.target.value)}>
                    {value && !knob.options.includes(value) && <option value={value}>{value}</option>}
                    {knob.options.map((option) => <option key={option} value={option}>{option}</option>)}
                </Select>
            ) : (
                <TextInput aria-label={knob.label} value={value ?? ''} onChange={(e) => onChange(e.target.value)} />
            )}
        </Field>
    );
}

// --- what makes it hers -----------------------------------------------------------

function StylePanel({ config, update, presets, providers }) {
    const [settings, setSettings] = useState([]);
    useEffect(() => {
        api.settingsSection('voice').then((data) => setSettings(data.settings)).catch(() => { });
    }, []);
    if (!settings.length) return null;

    const style = config.voice || {};
    const change = (patch) => update('voice', { ...style, ...patch });
    const at = (key) => settings.find((s) => s.key === key) || {};
    const valueOf = (key) => style[key] ?? at(key).default;
    const current = presetOf(style, presets, settings);
    const signed = (v) => `${v > 0 ? '+' : ''}${v}`;

    return (
        <>
            <Group title="Style" description="On top of whichever engine speaks, so it stays hers when you change it.">
                <div role="group" aria-label="Presets" className="flex flex-wrap gap-1.5">
                    {Object.keys(presets).map((name) => (
                        <button
                            key={name} type="button" aria-pressed={name === current}
                            onClick={() => change(dialsOf(presets[name], settings))}
                            className={cn(
                                'rounded-full border px-3 py-1.5 text-[12px] font-medium capitalize transition-colors',
                                name === current ? 'border-transparent bg-text text-bg' : 'border-line text-dim hover:border-line-strong hover:text-text',
                            )}
                        >
                            {name}
                        </button>
                    ))}
                    {current === null && (
                        <span className="self-center px-1 text-[11px] text-faint">Your own</span>
                    )}
                </div>
                <div className="grid gap-x-5 gap-y-4 sm:grid-cols-2">
                    {dials(settings).map((dial) => (
                        <div key={dial.key} title={dial.help}>
                            <Slider
                                label={dial.label} min={dial.min} max={dial.max} step={dial.step}
                                value={Number(valueOf(dial.key))} onChange={(v) => change({ [dial.key]: v })}
                                format={dial.min < 0 ? signed : undefined}
                            />
                            <p className="mt-1 text-[11px] leading-snug text-faint">{dial.help}</p>
                        </div>
                    ))}
                </div>
                <CheckRow
                    checked={valueOf('mood_pitch')} onChange={(v) => change({ mood_pitch: v })}
                    title={at('mood_pitch').label} help={at('mood_pitch').help}
                />
            </Group>

            <Pronunciations
                help={at('pronunciations').help}
                value={valueOf('pronunciations')} onChange={(v) => change({ pronunciations: v })}
            />

            <Group title={at('backup').label} description={at('backup').help}>
                <Select aria-label={at('backup').label} value={valueOf('backup')} onChange={(e) => change({ backup: e.target.value })}>
                    {(at('backup').options || []).filter((id) => id !== config.tts_provider).map((id) => (
                        <option key={id} value={id}>
                            {id === 'off' ? 'Nobody: the line is lost' : providers.find((p) => p.id === id)?.label || id}
                        </option>
                    ))}
                </Select>
            </Group>
        </>
    );
}

function Pronunciations({ value, onChange }) {
    const rows = readPronunciations(value);
    const write = (next) => onChange(writePronunciations(next));
    const edit = (index, patch) => write(rows.map((row, i) => (i === index ? { ...row, ...patch } : row)));
    return (
        <Group title="How to say it" description="Names and acronyms an engine gets wrong. She still writes them the normal way.">
            {rows.length > 0 && (
                <ul className="space-y-2">
                    {rows.map((row, index) => (
                        // the row is its place in the list: its words change while they are typed
                        <li key={index} className="flex items-center gap-2">
                            <TextInput aria-label="Written" placeholder="written: GG" value={row.written}
                                onChange={(e) => edit(index, { written: e.target.value.replace('=', '') })} />
                            <span className="shrink-0 text-[11px] text-faint">is said</span>
                            <TextInput aria-label="Said" placeholder="gi gi" value={row.said}
                                onChange={(e) => edit(index, { said: e.target.value })} />
                            <IconButton size="sm" label="Remove" onClick={() => write(rows.filter((_, i) => i !== index))}>
                                <X size={13} />
                            </IconButton>
                        </li>
                    ))}
                </ul>
            )}
            <Button size="sm" variant="ghost" onClick={() => write([...rows, { written: '', said: '' }])}>
                <Plus size={13} /> Add a word
            </Button>
        </Group>
    );
}
