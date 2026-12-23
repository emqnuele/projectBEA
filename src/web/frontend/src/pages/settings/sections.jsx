import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../../api';
import { Field, Select, Slider, StoredSecret, TextInput, CheckRow } from '../../components/ui/fields';
import { Button } from '../../components/ui/controls';
import { AudioTuning, Group, OutputDevice, ProviderChoice, SecretState, TestButton } from './parts';
import { StagePreview } from './StagePreview';
import { ModelLibrary } from './ModelLibrary';
import { PromptEditor } from './PromptEditor';
import { createSchemaSection } from './SchemaSection';
import GamePanel from '../../components/console/GamePanel';
import { PersonalitySection } from './PersonalitySection';
import { StageLink } from './StageLink';

// What the engine can speak, asked of the engine. The copy that used to live
// here offered `jp`, which no transcriber has ever accepted.
function useVoiceCatalogue() {
    const [catalogue, setCatalogue] = useState({ languages: [], providers: [] });
    useEffect(() => {
        api.voices().then(setCatalogue).catch(() => { });
    }, []);
    return catalogue;
}

// --- who she is -------------------------------------------------------------

function MindSection({ config, update, updateSkill }) {
    const { languages } = useVoiceCatalogue();
    return (
        <>
            <Group
                title="Language"
                description={(
                    <>
                        She always answers in the language she was written to. This is the one she reaches for when she
                        speaks first. What she hears is set under{' '}
                        <Link to="/dashboard/settings/hearing" className="underline hover:text-text">Hearing</Link>.
                    </>
                )}
            >
                <Field label="Speaks first in" htmlFor="language">
                    <Select id="language" value={config.language || 'auto'} onChange={(e) => update('language', e.target.value)}>
                        {languages.map(({ code, label }) => (
                            <option key={code} value={code}>{label}</option>
                        ))}
                    </Select>
                </Field>
            </Group>

            <Group
                title="The files behind her"
                description="Her persona is a file on disk, not a text box. These point at which files."
            >
                <Field
                    label="Soul"
                    help="Who she is. Prepended to every context — chat, game, monologue."
                >
                    <TextInput
                        value={config.soul_path || ''}
                        onChange={(e) => update('soul_path', e.target.value)}
                        placeholder="data/prompts/soul.md"
                        className="font-mono"
                    />
                </Field>
                <Field
                    label="Operating manual"
                    help="How she works: how perceptions read, how she answers."
                >
                    <TextInput
                        value={config.operating_prompt_path || ''}
                        onChange={(e) => update('operating_prompt_path', e.target.value)}
                        placeholder="data/prompts/operating.md"
                        className="font-mono"
                    />
                </Field>
                <Field
                    label="Chat rules"
                    help="Only used when the operating manual is missing."
                >
                    <TextInput
                        value={config.system_prompt_path || ''}
                        onChange={(e) => update('system_prompt_path', e.target.value)}
                        placeholder="data/prompts/chat.md"
                        className="font-mono"
                    />
                </Field>
            </Group>

            <Group title="Idle thoughts" description="What she does when nothing has happened for a while.">
                <Field label="Speaks up after" help="Seconds of quiet before she says something unprompted.">
                    <TextInput
                        type="number"
                        value={config.skills?.monologue?.interval_seconds ?? 120}
                        onChange={(e) => updateSkill('monologue', 'interval_seconds', parseInt(e.target.value, 10) || 0)}
                        className="w-32"
                    />
                </Field>
            </Group>
        </>
    );
}

// --- what thinks for her ----------------------------------------------------

const LLM_PROVIDERS = [
    { id: 'openrouter', label: 'OpenRouter', blurb: 'One endpoint, almost any model.' },
    { id: 'openai', label: 'OpenAI', blurb: 'GPT models, called directly.' },
    { id: 'groq', label: 'Groq', blurb: 'Fastest inference, fewer models.' },
    { id: 'google', label: 'Google AI Studio', blurb: 'Gemini, with a free tier.' },
    { id: 'claude', label: 'Claude', blurb: 'Anthropic, called directly.' },
    { id: 'local', label: 'Local models', blurb: 'Ollama or LM Studio. No key, all offline.' },
    { id: 'openai_compat', label: 'Custom OpenAI', blurb: 'Any OpenAI-protocol server.' },
    { id: 'anthropic_compat', label: 'Custom Anthropic', blurb: 'Any Messages-protocol server.' },
];

const LLM_KEY_FIELDS = {
    openrouter: 'openrouter_key', openai: 'openai_key', groq: 'groq_key',
    google: 'google_key', claude: 'claude_key', local: 'local_key',
    openai_compat: 'openai_compat_key', anthropic_compat: 'anthropic_compat_key',
};

const LLM_MODEL_FIELDS = {
    openrouter: 'openrouter_model', openai: 'openai_model', groq: 'groq_model',
    google: 'google_model', claude: 'claude_model', local: 'local_model',
    openai_compat: 'openai_compat_model', anthropic_compat: 'anthropic_compat_model',
};

const LLM_URL_FIELDS = {
    local: 'local_base_url',
    openai_compat: 'openai_compat_base_url',
    anthropic_compat: 'anthropic_compat_base_url',
};

const LLM_KEY_PLACEHOLDERS = {
    openrouter: 'sk-or-…', openai: 'sk-…', groq: 'gsk-…', google: 'AIza…',
    claude: 'sk-ant-…', local: 'usually empty', openai_compat: 'if the endpoint wants one',
    anthropic_compat: 'if the endpoint wants one',
};

const LLM_MODEL_PLACEHOLDERS = {
    openrouter: 'deepseek/deepseek-v4-flash', openai: 'gpt-5', groq: 'openai/gpt-oss-120b',
    google: 'gemini-3.8-flash', claude: 'claude-sonnet-5', local: 'qwen3:8b',
    openai_compat: 'the model id the endpoint serves',
    anthropic_compat: 'the model id the endpoint serves',
};

function EngineSection({ config, update, secrets }) {
    const provider = config.llm_provider;
    const keyField = LLM_KEY_FIELDS[provider];
    const modelField = LLM_MODEL_FIELDS[provider];
    const urlField = LLM_URL_FIELDS[provider];

    return (
        <>
            <Group title="Provider" description="Where her thinking is done.">
                <ProviderChoice
                    value={provider}
                    onChange={(id) => update('llm_provider', id)}
                    columns={4}
                    options={LLM_PROVIDERS}
                />
            </Group>

            <Group title="Credentials">
                {urlField && (
                    <Field
                        label="Endpoint URL"
                        help={provider === 'local'
                            ? 'Ollama answers at :11434, LM Studio at :1234. No key, no account.'
                            : 'The base URL, ending in /v1 — without /chat/completions.'}
                    >
                        <TextInput
                            value={config[urlField] || ''}
                            onChange={(e) => update(urlField, e.target.value)}
                            placeholder={provider === 'local' ? 'http://localhost:11434/v1' : 'https://…/v1'}
                            className="font-mono"
                        />
                    </Field>
                )}

                <Field
                    label={provider === 'local' || urlField ? 'API key (optional)' : 'API key'}
                    action={<SecretState configured={secrets[keyField]} envHint="saved to .env" />}
                    help="Saved to .env, the only file keys are kept in. It is never sent back to this page."
                >
                    <StoredSecret
                        key={keyField}
                        value={config[keyField]}
                        stored={secrets[keyField]}
                        onChange={(next) => update(keyField, next)}
                        placeholder={LLM_KEY_PLACEHOLDERS[provider]}
                    />
                </Field>

                <Field label="Model" help="The exact identifier the provider expects.">
                    <TextInput
                        value={config[modelField] || ''}
                        onChange={(e) => update(modelField, e.target.value)}
                        placeholder={LLM_MODEL_PLACEHOLDERS[provider]}
                        className="font-mono"
                    />
                </Field>

                <TestButton label="Ask the model something" run={api.testLlm} />
            </Group>
        </>
    );
}

// --- how she sounds ---------------------------------------------------------

// A voice set by hand, or left behind by an engine that no longer lists it,
// has to stay visible: a select that silently drops it shows the wrong voice.
function VoiceOptions({ voices, current }) {
    return (
        <>
            {!voices.some((v) => v.id === current) && (
                // nothing set shows as nothing set, rather than as the first voice
                <option value={current || ''}>{current || '—'}</option>
            )}
            {voices.map((v) => (
                <option key={v.id} value={v.id}>{v.label}</option>
            ))}
        </>
    );
}


function VoiceSection({ config, update, secrets, devices }) {
    const provider = config.tts_provider;
    const { providers } = useVoiceCatalogue();
    const language = config.language || 'auto';
    const chosen = providers.find((p) => p.id === provider);
    // an engine with no voice in the language she is set to will be silent
    // every time she answers in it, and the log is the only place that said so
    const mute = chosen && !chosen.any_language && language !== 'auto' && !chosen.languages.includes(language);
    const forLanguage = (chosen?.voices || [])
        .filter((v) => language === 'auto' || v.language === language);

    return (
        <>
            <Group title="Engine" description="Changing this needs the engine restarted.">
                <ProviderChoice
                    value={provider}
                    onChange={(id) => update('tts_provider', id)}
                    columns={3}
                    options={providers.map((p) => ({ id: p.id, label: p.label, blurb: p.blurb }))}
                />
                {mute && (
                    <p className="mt-2 text-sm text-amber-600 dark:text-amber-400">
                        {chosen.label} has no voice in the language she is set to, so she
                        will be silent whenever she answers in it. Edge speaks all of them.
                    </p>
                )}
            </Group>

            {provider === 'edge' && (
                <Group title="Edge voice">
                    <Field label="Voice" help="Any EdgeTTS id works; these are the ones worth starting from.">
                        <Select value={config.tts_voice || ''} onChange={(e) => update('tts_voice', e.target.value)}>
                            <VoiceOptions voices={forLanguage} current={config.tts_voice} />
                        </Select>
                    </Field>
                    <div className="grid gap-3 sm:grid-cols-3">
                        <Field label="Pitch"><TextInput value={config.tts_pitch || ''} onChange={(e) => update('tts_pitch', e.target.value)} placeholder="+0Hz" /></Field>
                        <Field label="Rate"><TextInput value={config.tts_rate || ''} onChange={(e) => update('tts_rate', e.target.value)} placeholder="+0%" /></Field>
                        <Field label="Volume"><TextInput value={config.tts_volume || ''} onChange={(e) => update('tts_volume', e.target.value)} placeholder="+0%" /></Field>
                    </div>
                </Group>
            )}

            {provider === 'kokoro' && (
                <Group title="Kokoro voice" description="The voice pack ships English only.">
                    <Field label="Voice">
                        <Select value={config.kokoro_voice || ''} onChange={(e) => update('kokoro_voice', e.target.value)}>
                            <VoiceOptions voices={chosen?.voices || []} current={config.kokoro_voice} />
                        </Select>
                    </Field>
                    <Field label="Speed">
                        <TextInput
                            type="number" step="0.1"
                            value={config.kokoro_speed ?? 1}
                            onChange={(e) => update('kokoro_speed', parseFloat(e.target.value))}
                        />
                    </Field>
                </Group>
            )}

            {provider === 'orpheus' && (
                <Group title="Orpheus voice">
                    <Field label="API key" action={<SecretState configured={secrets.orpheus_key} />}>
                        <StoredSecret value={config.orpheus_key} stored={secrets.orpheus_key} onChange={(next) => update('orpheus_key', next)} />
                    </Field>
                    <Field label="Endpoint" action={<SecretState configured={secrets.orpheus_endpoint} />}>
                        <StoredSecret value={config.orpheus_endpoint} stored={secrets.orpheus_endpoint} onChange={(next) => update('orpheus_endpoint', next)} placeholder="https://model-…" />
                    </Field>
                    <Field label="Voice">
                        <Select value={config.orpheus_voice || ''} onChange={(e) => update('orpheus_voice', e.target.value)}>
                            <VoiceOptions voices={chosen?.voices || []} current={config.orpheus_voice} />
                        </Select>
                    </Field>
                </Group>
            )}

            {provider === 'openai_compat' && (
                <Group title="Custom endpoint" description="Any server speaking OpenAI's /audio/speech: Kokoro-FastAPI, speaches, LocalAI, OpenAI itself.">
                    <Field label="Base URL" help="Up to and including /v1.">
                        <TextInput value={config.tts_compat_base_url || ''} onChange={(e) => update('tts_compat_base_url', e.target.value)} placeholder="http://localhost:8880/v1" className="font-mono" />
                    </Field>
                    <Field label="API key" action={<SecretState configured={secrets.tts_compat_key} />}>
                        <StoredSecret value={config.tts_compat_key} stored={secrets.tts_compat_key} onChange={(next) => update('tts_compat_key', next)} placeholder="if the endpoint wants one" />
                    </Field>
                    <div className="grid gap-3 sm:grid-cols-3">
                        <Field label="Model"><TextInput value={config.tts_compat_model || ''} onChange={(e) => update('tts_compat_model', e.target.value)} placeholder="tts-1" className="font-mono" /></Field>
                        <Field label="Voice"><TextInput value={config.tts_compat_voice || ''} onChange={(e) => update('tts_compat_voice', e.target.value)} placeholder="alloy" className="font-mono" /></Field>
                        <Field label="Speed">
                            <TextInput
                                type="number" step="0.1"
                                value={config.tts_compat_speed ?? 1}
                                onChange={(e) => update('tts_compat_speed', parseFloat(e.target.value))}
                            />
                        </Field>
                    </div>
                </Group>
            )}

            <Group
                title="Where the audio goes"
                description="Point this at the virtual cable OBS is listening to, not at your speakers."
            >
                <OutputDevice config={config} update={update} devices={devices} />
                <AudioTuning config={config} update={update} />
                <TestButton label="Render a test line" run={api.testTts} />
            </Group>
        </>
    );
}

// --- how she hears ----------------------------------------------------------

const STT_PLACEHOLDERS = {
    groq: 'whisper-large-v3-turbo',
    openrouter: 'openai/whisper-large-v3-turbo',
    faster_whisper: 'small',
    openai_compat: 'whisper-1',
};

function HearingSection({ config, update, secrets }) {
    const provider = config.stt_provider;
    const local = provider === 'faster_whisper';
    const { languages } = useVoiceCatalogue();

    return (
        <>
            <Group title="Speech to text" description="Changing the provider needs the engine restarted.">
                <ProviderChoice
                    value={provider}
                    onChange={(id) => update('stt_provider', id)}
                    options={[
                        { id: 'faster_whisper', label: 'Local Whisper', blurb: 'Runs here. No key, nothing leaves the room.' },
                        { id: 'groq', label: 'Groq Whisper', blurb: 'whisper-large-v3-turbo, very fast.' },
                        { id: 'openrouter', label: 'OpenRouter', blurb: 'openai/whisper-large-v3-turbo.' },
                        { id: 'openai_compat', label: 'Custom OpenAI', blurb: 'Any server speaking /audio/transcriptions.' },
                    ]}
                />
                {provider === 'openai_compat' && (
                    <>
                        <Field label="Base URL" help="Up to and including /v1.">
                            <TextInput value={config.stt_compat_base_url || ''} onChange={(e) => update('stt_compat_base_url', e.target.value)} placeholder="http://localhost:8000/v1" className="font-mono" />
                        </Field>
                        <Field label="API key" action={<SecretState configured={secrets.stt_compat_key} />}>
                            <StoredSecret value={config.stt_compat_key} stored={secrets.stt_compat_key} onChange={(next) => update('stt_compat_key', next)} placeholder="if the endpoint wants one" />
                        </Field>
                    </>
                )}
                <Field
                    label="Model"
                    help={local
                        ? 'tiny, base, small, medium, large-v3, large-v3-turbo — or any faster-whisper model on Hugging Face. Downloaded on first use.'
                        : "Leave empty to use the provider's default."}
                >
                    <TextInput
                        value={config.stt_model || ''}
                        onChange={(e) => update('stt_model', e.target.value)}
                        placeholder={STT_PLACEHOLDERS[provider] || ''}
                        className="font-mono"
                    />
                </Field>
                <Field
                    label="Language"
                    htmlFor="stt_language"
                    help="Auto guesses on every turn and often gets short ones wrong. If everyone in the call speaks one language, pick it."
                >
                    <Select id="stt_language" value={config.stt_language || 'auto'} onChange={(e) => update('stt_language', e.target.value)}>
                        {languages.map(({ code, label }) => (
                            <option key={code} value={code}>{label}</option>
                        ))}
                    </Select>
                </Field>
            </Group>

            {local && (
                <Group title="Local Whisper" description="How it runs on this machine. Changing any of these reloads the model.">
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
                                <option value="auto">Auto</option>
                                <option value="int8">int8</option>
                                <option value="int8_float16">int8_float16</option>
                                <option value="float16">float16</option>
                                <option value="float32">float32</option>
                            </Select>
                        </Field>
                    </div>
                    <Field label="Where the weights live">
                        <TextInput
                            value={config.faster_whisper_download_root || ''}
                            onChange={(e) => update('faster_whisper_download_root', e.target.value)}
                            placeholder="data/models/whisper"
                            className="font-mono"
                        />
                    </Field>
                    <CheckRow
                        checked={config.faster_whisper_vad ?? true}
                        onChange={(value) => update('faster_whisper_vad', value)}
                        title="Drop silence before transcribing"
                        help="Whisper invents words for silence. Leave this on unless it is clipping quiet speech."
                    />
                </Group>
            )}
        </>
    );
}

// --- the stream -------------------------------------------------------------

/** One row per mood, so a map is edited where the moods actually are. */
function MoodMap({ moods, values, onChange, placeholder, options }) {
    if (!moods.length) return <p className="text-[12px] text-faint">No moods are configured.</p>;
    return (
        <div className="grid gap-2">
            {moods.map((mood) => (
                <div key={mood} className="grid items-center gap-2 sm:grid-cols-[7rem_1fr]">
                    <span className="font-mono text-[10px] uppercase tracking-wider text-dim">{mood}</span>
                    {options ? (
                        <Select value={values[mood] || ''} onChange={(e) => onChange(mood, e.target.value)}>
                            <option value="">— none —</option>
                            {options.map((o) => (
                                <option key={o.id} value={o.id}>{o.label}</option>
                            ))}
                        </Select>
                    ) : (
                        <TextInput
                            value={values[mood] || ''}
                            onChange={(e) => onChange(mood, e.target.value)}
                            placeholder={placeholder}
                            className="font-mono text-[11px]"
                        />
                    )}
                </div>
            ))}
        </div>
    );
}

function VTubeStudioGroups({ stage, moods, updateStage, updateStageMap, model, setModel }) {
    // one call does both jobs: it reports the connection and fills the pickers
    const load = async () => {
        const found = await api.vtsModel();
        setModel(found);
        return {
            ok: found.ok,
            message: found.message,
            detail: found.ok
                ? `${found.expressions.length} expressions, ${found.hotkeys.length} hotkeys`
                : null,
        };
    };

    return (
        <>
            <Group title="VTube Studio" description="Not bundled and not required: if you run it, she can drive it. Your model stays yours.">
                <div className="grid gap-3 sm:grid-cols-[1fr_7rem]">
                    <Field label="Host">
                        <TextInput value={stage.vts_host || ''} onChange={(e) => updateStage('vts_host', e.target.value)} className="font-mono" />
                    </Field>
                    <Field label="Port" help="8001 by default.">
                        <TextInput type="number" value={stage.vts_port ?? 8001} onChange={(e) => updateStage('vts_port', parseInt(e.target.value, 10) || 0)} />
                    </Field>
                </div>
                <p className="text-[11px] leading-snug text-faint">
                    The first time she connects, VTube Studio asks you to allow the plugin. Say yes in its window;
                    the token is stored under <span className="font-mono">data/</span> and never leaves this machine.
                </p>
                <TestButton label="Test the connection" run={load} />
                <CheckRow
                    checked={Boolean(stage.vts_life)}
                    onChange={(v) => updateStage('vts_life', v)}
                    title="Keep her alive without a webcam"
                    help="She moves her head, eyes and eyelids on her own, the way the 3D body does, and tells VTube Studio a face is found. Leave it off if you drive the model with face tracking."
                />
            </Group>

            <Group title="A face per mood" description="Expressions come from your model, so pick from what it actually has.">
                <MoodMap
                    moods={moods}
                    values={stage.vts_expressions || {}}
                    onChange={(mood, value) => updateStageMap('vts_expressions', mood, value)}
                    placeholder="angry.exp3.json"
                    options={model?.expressions?.map((name) => ({ id: name, label: name }))}
                />
            </Group>

            <Group title="A behaviour per mood" description="Hotkeys as your model defines them.">
                <MoodMap
                    moods={moods}
                    values={stage.vts_clips || {}}
                    onChange={(mood, value) => updateStageMap('vts_clips', mood, value)}
                    placeholder="hotkey id"
                    options={model?.hotkeys?.map((h) => ({ id: h.id, label: h.name || h.id }))}
                />
            </Group>
        </>
    );
}

const AVATAR_BACKENDS = [
    { id: 'png', label: 'Images', blurb: 'One picture per mood, swapped in OBS.' },
    { id: 'model', label: '3D model', blurb: 'A VRM you bring, rendered in a browser source.' },
    { id: 'vtube_studio', label: 'VTube Studio', blurb: 'Your own Live2D model, driven over its API.' },
];

const CAPTION_BACKENDS = [
    { id: 'obs', label: 'OBS text', blurb: 'Typed into a text source.' },
    { id: 'stage', label: 'Browser source', blurb: 'Typed in the page, one message instead of one per letter.' },
    { id: 'off', label: 'Off', blurb: 'She speaks, nothing is written.' },
];

function StreamSection({ config, update, secrets, setConfig, adoptSaved }) {
    const stage = config.stage || {};
    const avatarBackend = stage.avatar_backend || 'png';
    const captionBackend = stage.caption_backend || 'obs';

    const updateStage = (key, value) => setConfig((prev) => ({
        ...prev,
        stage: { ...(prev.stage || {}), [key]: value },
    }));
    const updateStageMap = (key, mood, value) => setConfig((prev) => ({
        ...prev,
        stage: { ...(prev.stage || {}), [key]: { ...((prev.stage || {})[key] || {}), [mood]: value } },
    }));
    const updateAvatar = (mood, state, value) => setConfig((prev) => ({
        ...prev,
        avatar_map: { ...prev.avatar_map, [mood]: { ...prev.avatar_map[mood], [state]: value } },
    }));

    const pngInPage = avatarBackend === 'png' && stage.png_render === 'stage';
    const needsObs = (avatarBackend === 'png' && !pngInPage) || captionBackend === 'obs';
    // read from the settings being edited, not the saved ones, so the lists agree before saving
    const baseClips = new Set([stage.idle_clip, ...Object.values(stage.state_clips || {})].filter(Boolean));
    const moods = Object.keys(config.avatar_map || {});

    // what is actually installed in the clips folder, so the picker offers real
    // names instead of a text box where a typo is silent until you are live
    const [clips, setClips] = useState([]);
    const [clipsVersion, setClipsVersion] = useState(0);
    // a model shown in the preview without being put on stage
    const [previewId, setPreviewId] = useState(null);
    // what VTube Studio answered, held here so the preview and the pickers are
    // looking at the same connection instead of each asking on their own
    const [vtsModel, setVtsModel] = useState(null);
    useEffect(() => {
        if (avatarBackend !== 'model') return;
        api.stageClips()
            .then((list) => setClips(Array.isArray(list) ? list : []))
            .catch(() => setClips([]));
    }, [avatarBackend, stage.clips_dir, clipsVersion]);

    return (
        <>
            <Group title="How she appears" description="Two independent choices: the body, and the words on screen.">
                <Field label="Avatar" help="What the audience actually sees of her.">
                    <ProviderChoice
                        value={avatarBackend}
                        onChange={(id) => updateStage('avatar_backend', id)}
                        options={AVATAR_BACKENDS}
                        columns={3}
                    />
                </Field>
                <Field
                    label="Speech bubble"
                    help={(avatarBackend === 'model' || pngInPage) && captionBackend === 'obs'
                        ? 'She is already in the browser source: typing her words there too sends one message per line instead of one OBS request per letter.'
                        : 'How her words are shown while she talks.'}
                >
                    <ProviderChoice
                        value={captionBackend}
                        onChange={(id) => updateStage('caption_backend', id)}
                        options={CAPTION_BACKENDS}
                        columns={3}
                    />
                </Field>
            </Group>

            <StagePreview
                config={config}
                vtsStatus={vtsModel}
                previewId={previewId}
                onStopPreview={() => setPreviewId(null)}
                gestures={clips.filter((c) => !baseClips.has(c.name)).map((c) => c.name)}
            />

            {(avatarBackend === 'model' || pngInPage || captionBackend === 'stage') && (
                <Group title="The browser source" description="Add this URL to OBS as a Browser Source. Tick 'Shutdown source when not visible' off, so she keeps her pose.">
                    <StageLink />
                </Group>
            )}

            {needsObs && (
                <Group title="OBS" description="She swaps the avatar and types into a text source over WebSocket.">
                    <div className="grid gap-3 sm:grid-cols-[1fr_7rem]">
                        <Field label="Host"><TextInput value={config.obs_host || ''} onChange={(e) => update('obs_host', e.target.value)} className="font-mono" /></Field>
                        <Field label="Port">
                            <TextInput
                                type="number"
                                value={config.obs_port ?? 4455}
                                onChange={(e) => update('obs_port', parseInt(e.target.value, 10) || 0)}
                            />
                        </Field>
                    </div>
                    <Field label="Password" action={<SecretState configured={secrets.obs_password} />}>
                        <StoredSecret value={config.obs_password} stored={secrets.obs_password} onChange={(next) => update('obs_password', next)} />
                    </Field>
                    <TestButton label="Connect to OBS" run={api.testObs} />
                </Group>
            )}

            {((avatarBackend === 'png' && !pngInPage) || captionBackend === 'obs') && (
                <Group title="Sources" description="The names exactly as they appear in your OBS scene.">
                    {avatarBackend === 'png' && !pngInPage && (
                        <>
                            <ProviderChoice
                                value={config.obs_source_type}
                                onChange={(id) => update('obs_source_type', id)}
                                options={[
                                    { id: 'image', label: 'Image source', blurb: 'Static PNG avatars.' },
                                    { id: 'media', label: 'Media source', blurb: 'Video or animated files.' },
                                ]}
                            />
                            <Field label="Avatar source">
                                <TextInput value={config.obs_avatar_source || ''} onChange={(e) => update('obs_avatar_source', e.target.value)} className="font-mono" />
                            </Field>
                        </>
                    )}
                    {captionBackend === 'obs' && (
                        <Field label="Text source">
                            <TextInput value={config.obs_text_source || ''} onChange={(e) => update('obs_text_source', e.target.value)} className="font-mono" />
                        </Field>
                    )}
                </Group>
            )}

            {captionBackend !== 'off' && (
                <Group title="The text bubble" description="How her words appear on screen while she talks.">
                    <div className="grid gap-3 sm:grid-cols-2">
                        <Field label="Line width">
                            <TextInput type="number" value={config.text_line_width ?? 0} onChange={(e) => update('text_line_width', parseInt(e.target.value, 10) || 0)} />
                        </Field>
                        <Field label="Font size">
                            <TextInput type="number" value={config.text_font_size ?? 0} onChange={(e) => update('text_font_size', parseInt(e.target.value, 10) || 0)} />
                        </Field>
                        <Field label="Typing delay" help="Seconds between characters.">
                            <TextInput type="number" step="0.01" value={config.typing_delay ?? 0} onChange={(e) => update('typing_delay', parseFloat(e.target.value))} />
                        </Field>
                        <Field label="Minimum time on screen" help="Seconds a short line stays up.">
                            <TextInput type="number" step="0.1" value={config.text_min_duration ?? 2} onChange={(e) => update('text_min_duration', parseFloat(e.target.value))} />
                        </Field>
                    </div>
                </Group>
            )}

            {avatarBackend === 'png' && (
                <Group title="Avatar" description="One image per mood, one for idle and one for talking.">
                    <Field label="Drawn in" help="In the browser source the mouth follows her voice and nothing waits on OBS.">
                        <ProviderChoice
                            value={stage.png_render || 'obs'}
                            onChange={(id) => updateStage('png_render', id)}
                            options={[
                                { id: 'obs', label: 'OBS source', blurb: 'The picture is swapped in an image or media source.' },
                                { id: 'stage', label: 'Browser source', blurb: 'The page draws her: the mouth flaps with her voice, she breathes and blinks.' },
                            ]}
                        />
                    </Field>
                    <Field label="Image folder">
                        <TextInput value={config.png_dir || ''} onChange={(e) => update('png_dir', e.target.value)} className="font-mono" />
                    </Field>
                    {Object.entries(config.avatar_map || {}).map(([mood, paths]) => (
                        <div key={mood} className="rounded-b2 border border-line bg-fill p-3">
                            <p className="mb-2.5 font-mono text-[10px] uppercase tracking-wider text-dim">{mood}</p>
                            <div className="grid gap-2.5 sm:grid-cols-2">
                                <Field label="Idle">
                                    <TextInput value={paths.idle || ''} onChange={(e) => updateAvatar(mood, 'idle', e.target.value)} className="font-mono text-[11px]" />
                                </Field>
                                <Field label="Talking">
                                    <TextInput value={paths.talking || ''} onChange={(e) => updateAvatar(mood, 'talking', e.target.value)} className="font-mono text-[11px]" />
                                </Field>
                                {pngInPage && (
                                    <>
                                        <Field label="Mouth shut, mid-line" help="Optional. Without it the mouth flaps between idle and talking.">
                                            <TextInput value={paths.talking_closed || ''} onChange={(e) => updateAvatar(mood, 'talking_closed', e.target.value)} className="font-mono text-[11px]" />
                                        </Field>
                                        <Field label="Blinking" help="Optional. Shown for a moment every few seconds.">
                                            <TextInput value={paths.blink || ''} onChange={(e) => updateAvatar(mood, 'blink', e.target.value)} className="font-mono text-[11px]" />
                                        </Field>
                                    </>
                                )}
                            </div>
                        </div>
                    ))}
                </Group>
            )}

            {avatarBackend === 'model' && (
                <>
                    <ModelLibrary
                        stage={stage}
                        adoptSaved={adoptSaved}
                        previewId={previewId}
                        onPreview={setPreviewId}
                        onClipsChanged={() => setClipsVersion((v) => v + 1)}
                    />

                    <Group title="How she is shown" description="Framing, motion and the clips folder.">
                        <Field label="Model file" help="Set by choosing a model above. Type a path only for a .vrm kept outside the library.">
                            <TextInput value={stage.model_path || ''} onChange={(e) => updateStage('model_path', e.target.value)} placeholder="data/models/AvatarSample_B.vrm" className="font-mono" />
                        </Field>
                        <Field label="Light" help="Judge it in the preview: saving applies it to the browser source live.">
                            <ProviderChoice
                                value={stage.light_preset || 'flat'}
                                onChange={(id) => updateStage('light_preset', id)}
                                options={[
                                    { id: 'flat', label: 'Flat', blurb: 'One light from the camera side and an even fill. The original look.' },
                                    { id: 'soft', label: 'Soft', blurb: 'A warm key, a cool fill and sky light: gentler shadows.' },
                                    { id: 'studio', label: 'Studio', blurb: 'Key, fill and a light from behind that outlines her.' },
                                ]}
                                columns={3}
                            />
                        </Field>
                        <Field label="Framing" help="Computed from the head bone, so any model is framed the same way.">
                            <ProviderChoice
                                value={stage.shot || 'bust'}
                                onChange={(id) => updateStage('shot', id)}
                                options={[
                                    { id: 'bust', label: 'Bust', blurb: 'Head and shoulders.' },
                                    { id: 'half', label: 'Half', blurb: 'From the hips up.' },
                                    { id: 'full', label: 'Full', blurb: 'All of her.' },
                                ]}
                                columns={3}
                            />
                        </Field>
                        <div className="grid gap-3 sm:grid-cols-2">
                            <Field label="Behaviours folder" help="The .vrma clips she can play.">
                                <TextInput value={stage.clips_dir || ''} onChange={(e) => updateStage('clips_dir', e.target.value)} className="font-mono" />
                            </Field>
                            <Field label="Lip sync rate" help="Mouth updates per second.">
                                <TextInput type="number" value={stage.lipsync_fps ?? 30} onChange={(e) => updateStage('lipsync_fps', parseInt(e.target.value, 10) || 30)} />
                            </Field>
                        </div>
                        <Field label="Idle motion" help="The clip always playing under her, so she never stands in a T-pose. Without one she holds a still pose with her arms down.">
                            <Select value={stage.idle_clip || ''} onChange={(e) => updateStage('idle_clip', e.target.value)}>
                                <option value="">— still pose —</option>
                                {stage.idle_clip && !clips.some((c) => c.name === stage.idle_clip) && (
                                    <option value={stage.idle_clip}>{stage.idle_clip} (not installed)</option>
                                )}
                                {clips.map((c) => (
                                    <option key={c.name} value={c.name}>{c.name}</option>
                                ))}
                            </Select>
                        </Field>
                    </Group>

                    <Group title="Her face" description="How strongly a mood reads on this model. Saving applies it to the browser source live.">
                        <Slider
                            label="Expression strength"
                            value={Number(stage.expression_intensity ?? 0.7)}
                            onChange={(v) => updateStage('expression_intensity', v)}
                            step={0.05}
                            format={(v) => `${Math.round(v * 100)}%`}
                        />
                        <Slider
                            label="Lip sync under a strong emotion"
                            value={Number(stage.mouth_under_emotion ?? 0.5)}
                            onChange={(v) => updateStage('mouth_under_emotion', v)}
                            step={0.05}
                            format={(v) => `${Math.round(v * 100)}%`}
                        />
                        <CheckRow
                            checked={stage.face_blend_blink ?? true}
                            onChange={(v) => updateStage('face_blend_blink', v)}
                            title="Soften blinks under a smile"
                            help="A face whose eyes are already shut does not close them a second time when she blinks."
                        />
                    </Group>

                    <Group title="A behaviour per mood" description="Optional. Leave one empty and she just changes expression.">
                        <MoodMap
                            moods={moods}
                            values={stage.mood_clips || {}}
                            onChange={(mood, value) => updateStageMap('mood_clips', mood, value)}
                            placeholder="wave"
                            options={clips.filter((c) => !baseClips.has(c.name)).map((c) => ({ id: c.name, label: c.name }))}
                        />
                    </Group>
                </>
            )}

            {avatarBackend === 'vtube_studio' && (
                <VTubeStudioGroups
                    stage={stage}
                    moods={moods}
                    updateStage={updateStage}
                    updateStageMap={updateStageMap}
                    model={vtsModel}
                    setModel={setVtsModel}
                />
            )}
        </>
    );
}

// --- where she is -----------------------------------------------------------

// --- her game ---------------------------------------------------------------

const MinecraftSettings = createSchemaSection('minecraft');

function WorldSection({ config, updateSkill }) {
    const [editing, setEditing] = useState(null);
    const minecraft = config.skills?.minecraft || {};

    const prompts = [
        {
            key: 'system_prompt',
            title: 'How she plays',
            blurb: 'Playing and talking at once, the people around her, the survival guide.',
        },
    ];

    return (
        <>
            <GamePanel />

            <MinecraftSettings />

            <Group title="Instructions" description="Leave one empty and she uses the shipped file.">
                {prompts.map(({ key, title, blurb }) => (
                    <div key={key} className="flex items-center justify-between gap-3 rounded-b2 border border-line bg-fill p-3">
                        <div className="min-w-0">
                            <p className="text-[12px] text-text">{title}</p>
                            <p className="mt-0.5 text-[11px] leading-snug text-faint">
                                {minecraft[key] ? `Rewritten — ${minecraft[key].length} characters` : blurb}
                            </p>
                        </div>
                        <Button size="sm" variant="outline" onClick={() => setEditing(key)}>Edit</Button>
                    </div>
                ))}
                <PromptEditor
                    open={Boolean(editing)}
                    value={(editing && minecraft[editing]) || ''}
                    onClose={() => setEditing(null)}
                    onSave={(text) => { updateSkill('minecraft', editing, text); setEditing(null); }}
                />
            </Group>
        </>
    );
}

// Everything the engine declares renders itself; the rest is hand-built because
// it does more than set a value (file pickers, provider trade-offs, live tests).
const SCHEMA_DRIVEN = [
    'speak', 'models', 'attention', 'rhythm', 'discord', 'telegram', 'twitch', 'youtube', 'screen', 'director', 'donations', 'web',
    'consciousness', 'memory', 'dream', 'affect',
];

export const SECTIONS = {
    personality: PersonalitySection,
    mind: MindSection,
    engine: EngineSection,
    voice: VoiceSection,
    hearing: HearingSection,
    stream: StreamSection,
    world: WorldSection,
    ...Object.fromEntries(SCHEMA_DRIVEN.map((key) => [key, createSchemaSection(key)])),
};
