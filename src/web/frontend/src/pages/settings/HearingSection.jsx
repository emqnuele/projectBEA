import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Cloud, Cpu, Mic, RotateCcw, Square } from 'lucide-react';
import { api } from '../../api';
import { micBlocked, openRecorder } from '../../companion/recorder';
import { pollWhileVisible } from '../../lib/poll';
import { earsState, earTraits, readPairs, writePairs } from '../../lib/voice';
import { Button } from '../../components/ui/controls';
import { CheckRow, Field, Select, TextInput } from '../../components/ui/fields';
import { useToast } from '../../state/ToastProvider';
import { Group } from './parts';
import { EngineAccess, EngineCards, PairRows } from './engines';
import { useVoiceCatalogue } from './useVoiceCatalogue';

const NOTHING = { providers: [], status: null, known: [] };

/**
 * How she hears: who writes down what is said, in which language, and the
 * names it has to get right.
 */
export function HearingSection({ config, update, secrets }) {
    const { languages } = useVoiceCatalogue();
    const [ears, refresh] = useEars();
    const engine = ears.providers.find((p) => p.id === config.stt_provider);
    const spoken = config.stt_language && config.stt_language !== 'auto' ? config.stt_language : config.language || 'auto';
    const deaf = engine && !engine.any_language && spoken !== 'auto' && !engine.languages.includes(spoken);
    const pick = (id) => update('stt_provider', id);

    return (
        <>
            <Group title="Engine" description="What turns speech into text. She keeps listening with the one she has until the new one is ready.">
                <EngineCards
                    icon={Cpu} title="On this machine" note="Free, and no voice leaves the room."
                    engines={ears.providers.filter((p) => p.local)} traits={earTraits}
                    value={config.stt_provider} onChange={pick}
                />
                <EngineCards
                    icon={Cloud} title="Over the internet" note="Nothing to compute here; what people say is sent out."
                    engines={ears.providers.filter((p) => !p.local)} traits={earTraits}
                    value={config.stt_provider} onChange={pick}
                />
                {deaf && (
                    <p className="text-[12px] leading-snug" style={{ color: 'var(--flux-err)' }}>
                        {engine.label} does not understand {nameOf(languages, spoken)}: it would write nonsense.
                    </p>
                )}
            </Group>

            <EarsTest ears={ears} chosen={config.stt_provider} onDone={refresh} />

            {engine && (
                <Group title={engine.label} description={engine.licence ? `Licence of the model: ${engine.licence}.` : null}>
                    <EngineAccess
                        engine={engine} config={config} update={update} secrets={secrets}
                        urlPlaceholder="http://localhost:8000/v1"
                    />
                    <ModelChoice engine={engine} value={config.stt_model || ''} onChange={(next) => update('stt_model', next)} />
                    <Field
                        label="Language"
                        htmlFor="stt_language"
                        help={engine.id === 'parakeet'
                            ? 'Parakeet always works it out from the sound. What you pick here is for the others, and for the one that listens if it fails.'
                            : 'Auto guesses on every turn and often gets short ones wrong. If everyone in the call speaks one language, pick it.'}
                    >
                        <Select id="stt_language" value={config.stt_language || 'auto'} onChange={(e) => update('stt_language', e.target.value)}>
                            {languages.map(({ code, label }) => <option key={code} value={code}>{label}</option>)}
                        </Select>
                    </Field>
                    {engine.id === 'faster_whisper' && <WhisperTuning config={config} update={update} />}
                </Group>
            )}

            <Names ears={ears} engine={engine} config={config} update={update} />
        </>
    );
}

const nameOf = (languages, code) => languages.find((l) => l.code === code)?.label || code;

/** The transcribers and how hers is doing, asked again while the page is open. */
function useEars() {
    const [ears, setEars] = useState(NOTHING);
    const refresh = useCallback(() => { api.ears().then(setEars).catch(() => { }); }, []);
    useEffect(() => {
        refresh();
        return pollWhileVisible(refresh, 4000);
    }, [refresh]);
    return [ears, refresh];
}

// --- does it work ---------------------------------------------------------------

// how many takes stay on screen: enough to compare the engines there are
const KEPT = 5;

/** Say something, read what she got. The same take can be given to the next engine too. */
function EarsTest({ ears, chosen, onDone }) {
    const toast = useToast();
    const recorder = useRef(null);
    const [phase, setPhase] = useState('idle');
    const [take, setTake] = useState(null);
    const [results, setResults] = useState([]);
    const blocked = micBlocked();
    const state = earsState(ears, chosen);
    const labelOf = (id) => ears.providers.find((p) => p.id === id)?.label || id;

    // leaving the page with the microphone open must not leave it hot
    useEffect(() => () => { recorder.current?.discard(); }, []);

    const listen = async (recording) => {
        setPhase('reading');
        try {
            const heard = await api.testEars(recording.blob, `take.${recording.extension}`);
            setResults((was) => [{ ...heard, at: Date.now() }, ...was].slice(0, KEPT));
        } catch (e) {
            toast.error('The test could not run', e.message);
        } finally {
            setPhase('idle');
            onDone();
        }
    };

    const start = async () => {
        try {
            recorder.current = await openRecorder();
            setPhase('recording');
        } catch (e) {
            toast.error('The microphone would not open', e.message);
        }
    };

    const stop = async () => {
        const open = recorder.current;
        recorder.current = null;
        const recording = await open.stop();
        setTake(recording);
        await listen(recording);
    };

    return (
        <Group title="Try it" description="Say a sentence with a name in it. She is not told about it, it only shows what she would have heard.">
            <div className="flex flex-wrap items-center gap-2.5">
                {phase === 'recording' ? (
                    <Button onClick={stop}><Square size={13} /> Stop, and read it</Button>
                ) : (
                    <Button onClick={start} loading={phase === 'reading'} disabled={Boolean(blocked) || !state.ready}>
                        <Mic size={14} /> Record
                    </Button>
                )}
                {take && phase === 'idle' && (
                    <Button variant="ghost" onClick={() => listen(take)} disabled={!state.ready}>
                        <RotateCcw size={13} /> Same words again
                    </Button>
                )}
                <span role="status" className="flex items-center gap-1.5 text-[11px] text-faint">
                    <span
                        className={phase === 'recording' || state.tone === 'busy' ? 'h-1.5 w-1.5 animate-pulse rounded-full' : 'h-1.5 w-1.5 rounded-full'}
                        style={{ background: TONES[phase === 'recording' ? 'live' : state.tone] }}
                    />
                    {phase === 'recording' ? 'Listening to you' : blocked || state.text(labelOf)}
                </span>
            </div>
            {results.length > 0 && (
                <ol className="space-y-1.5">
                    {results.map((result) => (
                        <li key={result.at} className="rounded-b2 border border-line bg-fill px-3 py-2.5">
                            <p className="flex items-baseline justify-between gap-3 text-[11px] text-faint">
                                <span className="font-semibold text-dim">{labelOf(result.provider)}</span>
                                <span className="font-mono tabular-nums">{result.ms} ms</span>
                            </p>
                            <p className="mt-1 text-[13px] leading-snug text-text" style={result.error ? { color: 'var(--flux-err)' } : undefined}>
                                {result.transcript || result.error || <span className="text-faint">Nothing that sounded like speech</span>}
                            </p>
                        </li>
                    ))}
                </ol>
            )}
        </Group>
    );
}

const TONES = {
    good: 'var(--flux-act)', bad: 'var(--flux-err)', busy: 'var(--vital)', live: 'var(--flux-err)', off: 'var(--text-faint)',
};

// --- which model ------------------------------------------------------------------

function ModelChoice({ engine, value, onChange }) {
    if (!engine.models.length) return null;
    const known = engine.models.includes(value);
    return (
        <Field
            label="Model"
            help={engine.local
                ? 'Downloaded on first use. Any faster-whisper model on Hugging Face works too.'
                : 'Left empty, or with the name of another service’s model, it uses the first of these.'}
        >
            {engine.models.length > 1 && (
                <Select aria-label="Model" value={known ? value : ''} onChange={(e) => onChange(e.target.value)}>
                    {!known && <option value="">{value || `${engine.models[0]} (default)`}</option>}
                    {engine.models.map((model) => <option key={model} value={model}>{model}</option>)}
                </Select>
            )}
            {engine.open_models && (
                <TextInput
                    aria-label="Model id" value={value} placeholder={engine.models[0]} className="font-mono"
                    onChange={(e) => onChange(e.target.value)}
                />
            )}
        </Field>
    );
}

function WhisperTuning({ config, update }) {
    return (
        <>
            <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Device" help="Auto uses the GPU when there is one; on an Apple Silicon Mac only for medium and large-v3-turbo, since smaller models make more mistakes on its GPU.">
                    <Select value={config.faster_whisper_device || 'auto'} onChange={(e) => update('faster_whisper_device', e.target.value)}>
                        <option value="auto">Auto</option>
                        <option value="cpu">CPU</option>
                        <option value="cuda">CUDA</option>
                        <option value="mlx">Apple GPU (MLX)</option>
                    </Select>
                </Field>
                <Field label="Precision" help="Auto means int8 on a CPU and float16 on a GPU. Choosing one keeps a Mac on the CPU.">
                    <Select value={config.faster_whisper_compute_type || 'auto'} onChange={(e) => update('faster_whisper_compute_type', e.target.value)}>
                        {['auto', 'int8', 'int8_float16', 'float16', 'float32'].map((type) => (
                            <option key={type} value={type}>{type === 'auto' ? 'Auto' : type}</option>
                        ))}
                    </Select>
                </Field>
            </div>
            <CheckRow
                checked={config.faster_whisper_vad ?? true}
                onChange={(value) => update('faster_whisper_vad', value)}
                title="Drop silence before transcribing"
                help="Whisper invents words for silence. Leave this on unless it is clipping quiet speech."
            />
        </>
    );
}

// --- the names, and who listens when she cannot ------------------------------------

function Names({ ears, engine, config, update }) {
    const hearing = config.hearing || {};
    const change = (patch) => update('hearing', { ...hearing, ...patch });
    const words = hearing.vocabulary || [];
    const given = ears.known.filter((word) => !words.some((w) => w.toLowerCase() === word.toLowerCase()));
    const local = ears.providers.filter((p) => p.local && p.id !== config.stt_provider);

    return (
        <>
            <Group
                title="Names she should get right"
                description={engine?.vocabulary
                    ? `${engine.label} listens for these, and what it writes is checked against them once more.`
                    : 'What was heard is checked against these: a word that sounds the same becomes the right one.'}
            >
                <WordList words={words} onChange={(vocabulary) => change({ vocabulary })} />
                {given.length > 0 && (
                    <p className="text-[11px] leading-snug text-faint">
                        She already knows <span className="text-dim">{given.join(', ')}</span>.
                    </p>
                )}
            </Group>

            <Group title="Always a mistake" description="When she keeps hearing one thing for another. This is the last word, whichever engine listens.">
                <PairRows
                    rows={readPairs(hearing.corrections || [])}
                    onChange={(rows) => change({ corrections: writePairs(rows) })}
                    left={{ label: 'Heard', example: 'heard: bae' }} right={{ label: 'Meant', example: 'Bea' }}
                    between="means" add="Add a correction"
                />
            </Group>

            <Group title="If her ears fail" description="Who listens when hers cannot: no internet, no credit. It is loaded ahead, so it takes its memory all the time.">
                <Select aria-label="If her ears fail" value={hearing.backup || 'off'} onChange={(e) => change({ backup: e.target.value })}>
                    <option value="off">Nobody: the words are lost</option>
                    {local.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
                </Select>
            </Group>
        </>
    );
}

/** Words as chips: typed, then Enter or a comma. */
function WordList({ words, onChange }) {
    const [typed, setTyped] = useState('');
    const add = (text) => {
        const fresh = text.split(',').map((word) => word.trim()).filter(Boolean)
            .filter((word) => !words.some((w) => w.toLowerCase() === word.toLowerCase()));
        if (fresh.length) onChange([...words, ...new Set(fresh)]);
        setTyped('');
    };
    return (
        <div className="space-y-2.5">
            {words.length > 0 && (
                <ul className="flex flex-wrap gap-1.5">
                    {words.map((word) => (
                        <li key={word}>
                            <button
                                type="button" aria-label={`Remove ${word}`} onClick={() => onChange(words.filter((w) => w !== word))}
                                className="group flex items-center gap-1.5 rounded-full border border-line bg-fill px-3 py-1 text-[12px] text-text transition-colors hover:border-line-strong"
                            >
                                {word}
                                <span aria-hidden className="text-faint group-hover:text-text">×</span>
                            </button>
                        </li>
                    ))}
                </ul>
            )}
            <TextInput
                aria-label="Add a name" placeholder="Kaelthas, Factorio, Zorblax" value={typed}
                onChange={(e) => (e.target.value.endsWith(',') ? add(e.target.value) : setTyped(e.target.value))}
                onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add(typed); } }}
                onBlur={() => add(typed)}
            />
        </div>
    );
}
