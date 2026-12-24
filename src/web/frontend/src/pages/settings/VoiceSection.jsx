import React, { useEffect, useState } from 'react';
import { Check, Cloud, Cpu, Headphones, Plus, RefreshCw, X } from 'lucide-react';
import { api } from '../../api';
import { cn } from '../../lib/cn';
import {
    MAX_PARTS, dials, dialsOf, presetOf, readBlend, readCast, readPairs, shiftShare, voicesFor, writeBlend, writeCast,
    writePairs,
} from '../../lib/voice';
import { Button, IconButton } from '../../components/ui/controls';
import { CheckRow, Field, Select, Slider, TextInput } from '../../components/ui/fields';
import { AudioTuning, Group, OutputDevice, TestButton } from './parts';
import { EngineAccess, EngineCards, PairRows } from './engines';
import { HearButton, VoiceStudio } from './VoiceStudio';
import { useStudio } from './useStudio';
import { useVoiceCatalogue } from './useVoiceCatalogue';

/**
 * How she sounds: who makes the voice, which one it is, and what makes it hers.
 *
 * Every engine is drawn from what the server says of it, so one added there
 * shows up here with its voices, its key and its knobs.
 */
export function VoiceSection({ config, update, secrets, devices }) {
    const { providers, presets, languages, lines } = useVoiceCatalogue();
    const studio = useStudio(config, providers);
    const engine = providers.find((p) => p.id === config.tts_provider);
    const language = config.language || 'auto';
    // an engine with no voice in the language she is set to will be silent
    // every time she answers in it, and the log is the only place that said so
    const line = lines[language] || lines.en || '';
    const mute = engine && !engine.any_language && language !== 'auto' && !engine.languages.includes(language);

    return (
        <>
            <VoiceStudio studio={studio} line={line} config={config} providers={providers} update={update} />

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
                    config={config} update={update} secrets={secrets} studio={studio} line={line}
                />
            )}

            <Languages
                config={config} update={update} providers={providers} languages={languages} lines={lines} studio={studio}
            />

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

/** The chosen engine: its key, its address, its voice, and whatever else it can be set to. */
function EnginePanel({ engine, language, languages, config, update, secrets, studio, line }) {
    return (
        <Group title={engine.label} description={engine.licence ? `Licence of the voices: ${engine.licence}.` : null}>
            <EngineAccess
                engine={engine} config={config} update={update} secrets={secrets}
                urlPlaceholder="http://localhost:8880/v1"
            />

            <VoiceChoice
                engine={engine} language={language} languages={languages}
                stored={!engine.key_field || secrets[engine.key_field]}
                value={config[engine.voice_field] || ''} onChange={(next) => update(engine.voice_field, next)}
                studio={studio} line={line}
            />

            <Knobs knobs={engine.knobs} config={config} update={update} />
            <TestButton label="Test the voice she has now" run={api.testTts} />
        </Group>
    );
}

// --- which voice --------------------------------------------------------------

function VoiceChoice({ engine, value, onChange, language, languages, stored, studio, line }) {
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
        return (
            <>
                <BlendMixer voices={offered} all={voices} value={value} onChange={onChange} languages={languages} />
                <VoiceBrowser engine={engine} voices={offered} value={value} onChange={onChange} studio={studio} line={line} />
            </>
        );
    }
    return (
        <>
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
            <VoiceBrowser engine={engine} voices={offered} value={value} onChange={onChange} studio={studio} line={line} />
        </>
    );
}

/** Every voice with a play button, for choosing by ear instead of by name. */
function VoiceBrowser({ engine, voices, value, onChange, studio, line }) {
    const [open, setOpen] = useState(false);
    if (voices.length < 2) return null;
    return (
        <div>
            <Button size="sm" variant="ghost" aria-expanded={open} onClick={() => setOpen(!open)}>
                <Headphones size={13} /> {open ? 'Close the list' : `Listen to the ${voices.length} voices`}
            </Button>
            {open && (
                <ul className="mt-2 grid max-h-80 gap-1.5 overflow-y-auto pr-1 sm:grid-cols-2">
                    {voices.map((voice) => {
                        const chosen = voice.id === value;
                        return (
                            <li
                                key={voice.id}
                                className={cn('flex items-center gap-1.5 rounded-b2 border p-1.5', chosen ? 'border-line-strong bg-fill-2' : 'border-line bg-fill')}
                            >
                                <HearButton
                                    studio={studio} line={line} id={`voice:${voice.id}`} label={`Hear ${voice.label}`}
                                    changes={{ [engine.voice_field]: voice.id }}
                                />
                                <button
                                    type="button" aria-pressed={chosen} onClick={() => onChange(voice.id)}
                                    className="min-w-0 flex-1 truncate py-1 text-left text-[12px] font-medium text-text"
                                >
                                    {voice.label}
                                    {voice.about && <span className="font-normal text-faint"> · {voice.about}</span>}
                                </button>
                                {chosen && <Check size={13} className="mr-1 shrink-0" style={{ color: 'var(--vital)' }} />}
                            </li>
                        );
                    })}
                </ul>
            )}
        </div>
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

// --- who speaks the other languages -----------------------------------------------

/** She answers in the language she was written to. These are the ones another voice says. */
function Languages({ config, update, providers, languages, lines, studio }) {
    const style = config.voice || {};
    const rows = readCast(style.languages);
    const write = (next) => update('voice', { ...style, languages: writeCast(next) });
    const edit = (index, patch) => write(rows.map((row, i) => (i === index ? { ...row, ...patch } : row)));
    const spoken = languages.filter((l) => l.code !== 'auto');
    const taken = new Set([...rows.map((row) => row.language), config.language]);
    const free = spoken.filter((l) => !taken.has(l.code));
    const speaking = (code) => providers.filter((p) => p.any_language || p.languages.includes(code));

    // the engine she already has when it can, so that adding a row is one click
    const casting = (code) => {
        const able = speaking(code);
        const engine = able.find((p) => p.id === config.tts_provider) || able.find((p) => p.local) || able[0];
        return { language: code, engine: engine?.id || 'edge', voice: voicesFor(engine, code)[0]?.id || '' };
    };

    if (!providers.length) return null;
    return (
        <Group
            title="A voice for each language"
            description="She answers in the language she was written to. Give one its own voice, and her usual one says the rest."
        >
            {rows.length > 0 && (
                <ul className="space-y-2">
                    {rows.map((row, index) => {
                        const engine = providers.find((p) => p.id === row.engine);
                        const voices = voicesFor(engine, row.language);
                        const name = spoken.find((l) => l.code === row.language)?.label || row.language;
                        return (
                            <li key={row.language} className="grid grid-cols-[1fr_auto_auto] items-center gap-2 rounded-b2 border border-line bg-fill p-2 sm:grid-cols-[7rem_9rem_1fr_auto_auto]">
                                <span className="px-1 text-[13px] font-semibold text-text">{name}</span>
                                <span className="order-last col-span-3 sm:order-none sm:col-span-1">
                                    <Select
                                        aria-label={`Engine for ${name}`} value={row.engine}
                                        onChange={(e) => edit(index, {
                                            engine: e.target.value,
                                            voice: voicesFor(providers.find((p) => p.id === e.target.value), row.language)[0]?.id || '',
                                        })}
                                    >
                                        {speaking(row.language).map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
                                    </Select>
                                </span>
                                <span className="order-last col-span-3 sm:order-none sm:col-span-1">
                                    {voices.length > 0 ? (
                                        <Select aria-label={`Voice for ${name}`} value={row.voice} onChange={(e) => edit(index, { voice: e.target.value })}>
                                            <VoiceOptions voices={voices} current={row.voice} languages={languages} named={engine.voices} />
                                        </Select>
                                    ) : (
                                        <TextInput
                                            aria-label={`Voice for ${name}`} value={row.voice} placeholder="the voice id" className="font-mono"
                                            onChange={(e) => edit(index, { voice: e.target.value })}
                                        />
                                    )}
                                </span>
                                <HearButton
                                    studio={studio} line={lines[row.language] || lines.en} own id={`language:${row.language}`} label={`Hear ${name}`}
                                    changes={{ tts_provider: row.engine, language: row.language, ...(row.voice && engine ? { [engine.voice_field]: row.voice } : {}) }}
                                />
                                <IconButton size="sm" label={`Remove ${name}`} onClick={() => write(rows.filter((_, i) => i !== index))}>
                                    <X size={13} />
                                </IconButton>
                            </li>
                        );
                    })}
                </ul>
            )}
            {free.length > 0 && (
                <Select aria-label="Add a language" value="" onChange={(e) => write([...rows, casting(e.target.value)])}>
                    <option value="">Add a language…</option>
                    {free.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
                </Select>
            )}
        </Group>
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
    return (
        <Group title="How to say it" description="Names and acronyms an engine gets wrong. She still writes them the normal way.">
            <PairRows
                rows={readPairs(value)} onChange={(rows) => onChange(writePairs(rows))}
                left={{ label: 'Written', example: 'written: GG' }} right={{ label: 'Said', example: 'gi gi' }}
                between="is said" add="Add a word"
            />
        </Group>
    );
}
