import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../../api';
import { Field, Select, Slider, StoredSecret, TextInput, CheckRow } from '../../components/ui/fields';
import { Button } from '../../components/ui/controls';
import { Group, ProviderChoice, SecretState, TestButton } from './parts';
import { StagePreview } from './StagePreview';
import { ModelLibrary } from './ModelLibrary';
import { PromptEditor } from './PromptEditor';
import { createSchemaSection } from './SchemaSection';
import GamePanel from '../../components/console/GamePanel';
import { PersonalitySection } from './PersonalitySection';
import { HearingSection } from './HearingSection';
import { TuneSection } from './TuneSection';
import { VoiceSection } from './VoiceSection';
import { useVoiceCatalogue } from './useVoiceCatalogue';
import { StageLink } from './StageLink';
import { moodText } from '../../i18n/engine.js';
import { t } from '../../i18n/index.js';
import { Rich } from '../../i18n/Rich';

// --- who she is -------------------------------------------------------------

function MindSection({ config, update }) {
    const { languages } = useVoiceCatalogue();
    return (
        <>
            <Group
                title={t('common.language')}
                description={(
                    <>
                        <Rich id="settingsSections.sheAlwaysAnswersInThe" tags={{ link: (text) => <Link to="/dashboard/settings/hearing" className="underline hover:text-text">{text}</Link> }} />
                    </>
                )}
            >
                <Field label={t('settingsSections.speaksFirstIn')} htmlFor="language">
                    <Select id="language" value={config.language || 'auto'} onChange={(e) => update('language', e.target.value)}>
                        {languages.map(({ code, label }) => (
                            <option key={code} value={code}>{label}</option>
                        ))}
                    </Select>
                </Field>
            </Group>

            <Group
                title={t('settingsSections.theFilesBehindHer')}
                description={t('settingsSections.herPersonaIsAFile')}
            >
                <Field
                    label={t('settingsSections.soul')}
                    help={t('settingsSections.whoSheIsPrependedTo')}
                >
                    <TextInput
                        value={config.soul_path || ''}
                        onChange={(e) => update('soul_path', e.target.value)}
                        placeholder="data/prompts/soul.md"
                        className="font-mono"
                    />
                </Field>
                <Field
                    label={t('settingsSections.operatingManual')}
                    help={t('settingsSections.howSheWorksHowPerceptions')}
                >
                    <TextInput
                        value={config.operating_prompt_path || ''}
                        onChange={(e) => update('operating_prompt_path', e.target.value)}
                        placeholder="data/prompts/operating.md"
                        className="font-mono"
                    />
                </Field>
                <Field
                    label={t('settingsSections.chatRules')}
                    help={t('settingsSections.onlyUsedWhenTheOperating')}
                >
                    <TextInput
                        value={config.system_prompt_path || ''}
                        onChange={(e) => update('system_prompt_path', e.target.value)}
                        placeholder="data/prompts/chat.md"
                        className="font-mono"
                    />
                </Field>
            </Group>
        </>
    );
}

// --- what thinks for her ----------------------------------------------------

const LLM_PROVIDERS = [
    { id: 'openrouter', label: 'OpenRouter', get blurb() { return t('settingsSections.oneEndpointAlmostAnyModel'); } },
    { id: 'openai', label: 'OpenAI', get blurb() { return t('settingsSections.gptModelsCalledDirectly'); } },
    { id: 'groq', label: 'Groq', get blurb() { return t('settingsSections.fastestInferenceFewerModels'); } },
    { id: 'google', label: 'Google AI Studio', get blurb() { return t('settingsSections.geminiWithAFreeTier'); } },
    { id: 'claude', label: 'Claude', get blurb() { return t('settingsSections.anthropicCalledDirectly'); } },
    { id: 'local', get label() { return t('settingsSections.localModels'); }, get blurb() { return t('settingsSections.ollamaOrLmStudioNo'); } },
    { id: 'openai_compat', get label() { return t('settingsSections.customOpenai'); }, get blurb() { return t('settingsSections.anyOpenaiProtocolServer'); } },
    { id: 'anthropic_compat', get label() { return t('settingsSections.customAnthropic'); }, get blurb() { return t('settingsSections.anyMessagesProtocolServer'); } },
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
    claude: 'sk-ant-…', get local() { return t('settingsSections.usuallyEmpty'); }, get openai_compat() { return t('settingsSections.ifTheEndpointWantsOne'); },
    get anthropic_compat() { return t('settingsSections.ifTheEndpointWantsOne'); },
};

const LLM_MODEL_PLACEHOLDERS = {
    openrouter: 'deepseek/deepseek-v4-flash', openai: 'gpt-5', groq: 'openai/gpt-oss-120b',
    google: 'gemini-3.8-flash', claude: 'claude-sonnet-5', local: 'qwen3:8b',
    get openai_compat() { return t('settingsSections.theModelIdTheEndpoint'); },
    get anthropic_compat() { return t('settingsSections.theModelIdTheEndpoint'); },
};

function EngineSection({ config, update, secrets }) {
    const provider = config.llm_provider;
    const keyField = LLM_KEY_FIELDS[provider];
    const modelField = LLM_MODEL_FIELDS[provider];
    const urlField = LLM_URL_FIELDS[provider];

    return (
        <>
            <Group title={t('settingsSections.provider')} description={t('settingsSections.whereHerThinkingIsDone')}>
                <ProviderChoice
                    value={provider}
                    onChange={(id) => update('llm_provider', id)}
                    columns={4}
                    options={LLM_PROVIDERS}
                />
            </Group>

            <Group title={t('settingsSections.credentials')}>
                {urlField && (
                    <Field
                        label={t('settingsSections.endpointUrl')}
                        help={provider === 'local'
                            ? t('settingsSections.ollamaAnswersAt11434Lm')
                            : t('settingsSections.theBaseUrlEndingIn')}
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
                    label={provider === 'local' || urlField ? t('settingsSections.apiKeyOptional') : t('settingsSections.apiKey')}
                    action={<SecretState configured={secrets[keyField]} envHint={t('settingsSections.savedToEnv')} />}
                    help={t('settingsSections.savedToEnvTheOnly')}
                >
                    <StoredSecret
                        key={keyField}
                        value={config[keyField]}
                        stored={secrets[keyField]}
                        onChange={(next) => update(keyField, next)}
                        placeholder={LLM_KEY_PLACEHOLDERS[provider]}
                    />
                </Field>

                <Field label={t('common.model')} help={t('settingsSections.theExactIdentifierTheProvider')}>
                    <TextInput
                        value={config[modelField] || ''}
                        onChange={(e) => update(modelField, e.target.value)}
                        placeholder={LLM_MODEL_PLACEHOLDERS[provider]}
                        className="font-mono"
                    />
                </Field>

                <TestButton label={t('settingsSections.askTheModelSomething')} run={api.testLlm} />
            </Group>
        </>
    );
}

// --- the stream -------------------------------------------------------------

/** One row per mood, so a map is edited where the moods actually are. */
function MoodMap({ moods, values, onChange, placeholder, options }) {
    if (!moods.length) return <p className="text-[12px] text-faint">{t('settingsSections.noMoodsAreConfigured')}</p>;
    return (
        <div className="grid gap-2">
            {moods.map((mood) => (
                <div key={mood} className="grid items-center gap-2 sm:grid-cols-[7rem_1fr]">
                    <span className="font-mono text-[10px] uppercase tracking-wider text-dim">{moodText(mood)}</span>
                    {options ? (
                        <Select value={values[mood] || ''} onChange={(e) => onChange(mood, e.target.value)}>
                            <option value="">{t('settingsSections.none')}</option>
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
                ? t('settingsSections.expressionsHotkeys', { count: found.expressions.length, count2: found.hotkeys.length })
                : null,
        };
    };

    return (
        <>
            <Group title="VTube Studio" description={t('settingsSections.notBundledAndNotRequired')}>
                <div className="grid gap-3 sm:grid-cols-[1fr_7rem]">
                    <Field label={t('settingsSections.host')}>
                        <TextInput value={stage.vts_host || ''} onChange={(e) => updateStage('vts_host', e.target.value)} className="font-mono" />
                    </Field>
                    <Field label={t('settingsSections.port')} help={t('settingsSections.n8001ByDefault')}>
                        <TextInput type="number" value={stage.vts_port ?? 8001} onChange={(e) => updateStage('vts_port', parseInt(e.target.value, 10) || 0)} />
                    </Field>
                </div>
                <p className="text-[11px] leading-snug text-faint">
                    <Rich id="settingsSections.theFirstTimeSheConnects" tags={{ span: (text) => <span className="font-mono">{text}</span> }} />
                </p>
                <TestButton label={t('settingsSections.testTheConnection')} run={load} />
                <CheckRow
                    checked={Boolean(stage.vts_life)}
                    onChange={(v) => updateStage('vts_life', v)}
                    title={t('settingsSections.keepHerAliveWithoutA')}
                    help={t('settingsSections.sheMovesHerHeadEyes')}
                />
            </Group>

            <Group title={t('settingsSections.aFacePerMood')} description={t('settingsSections.expressionsComeFromYourModel')}>
                <MoodMap
                    moods={moods}
                    values={stage.vts_expressions || {}}
                    onChange={(mood, value) => updateStageMap('vts_expressions', mood, value)}
                    placeholder="angry.exp3.json"
                    options={model?.expressions?.map((name) => ({ id: name, label: name }))}
                />
            </Group>

            <Group title={t('settingsSections.aBehaviourPerMood')} description={t('settingsSections.hotkeysAsYourModelDefines')}>
                <MoodMap
                    moods={moods}
                    values={stage.vts_clips || {}}
                    onChange={(mood, value) => updateStageMap('vts_clips', mood, value)}
                    placeholder={t('settingsSections.hotkeyId')}
                    options={model?.hotkeys?.map((h) => ({ id: h.id, label: h.name || h.id }))}
                />
            </Group>
        </>
    );
}

const AVATAR_BACKENDS = [
    { id: 'png', get label() { return t('settingsSections.images'); }, get blurb() { return t('settingsSections.onePicturePerMoodSwapped'); } },
    { id: 'model', get label() { return t('settingsSections.n3dModel'); }, get blurb() { return t('settingsSections.aVrmYouBringRendered'); } },
    { id: 'vtube_studio', label: 'VTube Studio', get blurb() { return t('settingsSections.yourOwnLive2dModelDriven'); } },
];

const CAPTION_BACKENDS = [
    { id: 'obs', get label() { return t('settingsSections.obsText'); }, get blurb() { return t('settingsSections.typedIntoATextSource'); } },
    { id: 'stage', get label() { return t('settingsSections.browserSource'); }, get blurb() { return t('settingsSections.typedInThePageOne'); } },
    { id: 'off', get label() { return t('settingsSections.off'); }, get blurb() { return t('settingsSections.sheSpeaksNothingIsWritten'); } },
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
            <Group title={t('settingsSections.howSheAppears')} description={t('settingsSections.twoIndependentChoicesTheBody')}>
                <Field label={t('settingsSections.avatar')} help={t('settingsSections.whatTheAudienceActuallySees')}>
                    <ProviderChoice
                        value={avatarBackend}
                        onChange={(id) => updateStage('avatar_backend', id)}
                        options={AVATAR_BACKENDS}
                        columns={3}
                    />
                </Field>
                <Field
                    label={t('settingsSections.speechBubble')}
                    help={(avatarBackend === 'model' || pngInPage) && captionBackend === 'obs'
                        ? t('settingsSections.sheIsAlreadyInThe')
                        : t('settingsSections.howHerWordsAreShown')}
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
                <Group title={t('settingsSections.theBrowserSource')} description={t('settingsSections.addThisUrlToObs')}>
                    <StageLink />
                </Group>
            )}

            {needsObs && (
                <Group title="OBS" description={t('settingsSections.sheSwapsTheAvatarAnd')}>
                    <div className="grid gap-3 sm:grid-cols-[1fr_7rem]">
                        <Field label={t('settingsSections.host')}><TextInput value={config.obs_host || ''} onChange={(e) => update('obs_host', e.target.value)} className="font-mono" /></Field>
                        <Field label={t('settingsSections.port')}>
                            <TextInput
                                type="number"
                                value={config.obs_port ?? 4455}
                                onChange={(e) => update('obs_port', parseInt(e.target.value, 10) || 0)}
                            />
                        </Field>
                    </div>
                    <Field label={t('common.password')} action={<SecretState configured={secrets.obs_password} />}>
                        <StoredSecret value={config.obs_password} stored={secrets.obs_password} onChange={(next) => update('obs_password', next)} />
                    </Field>
                    <TestButton label={t('settingsSections.connectToObs')} run={api.testObs} />
                </Group>
            )}

            {((avatarBackend === 'png' && !pngInPage) || captionBackend === 'obs') && (
                <Group title={t('settingsSections.sources')} description={t('settingsSections.theNamesExactlyAsThey')}>
                    {avatarBackend === 'png' && !pngInPage && (
                        <>
                            <ProviderChoice
                                value={config.obs_source_type}
                                onChange={(id) => update('obs_source_type', id)}
                                options={[
                                    { id: 'image', label: t('settingsSections.imageSource'), blurb: t('settingsSections.staticPngAvatars') },
                                    { id: 'media', label: t('settingsSections.mediaSource'), blurb: t('settingsSections.videoOrAnimatedFiles') },
                                ]}
                            />
                            <Field label={t('settingsSections.avatarSource')}>
                                <TextInput value={config.obs_avatar_source || ''} onChange={(e) => update('obs_avatar_source', e.target.value)} className="font-mono" />
                            </Field>
                        </>
                    )}
                    {captionBackend === 'obs' && (
                        <Field label={t('settingsSections.textSource')}>
                            <TextInput value={config.obs_text_source || ''} onChange={(e) => update('obs_text_source', e.target.value)} className="font-mono" />
                        </Field>
                    )}
                </Group>
            )}

            {captionBackend !== 'off' && (
                <Group title={t('settingsSections.theTextBubble')} description={t('settingsSections.howHerWordsAppearOn')}>
                    <div className="grid gap-3 sm:grid-cols-2">
                        <Field label={t('settingsSections.lineWidth')}>
                            <TextInput type="number" value={config.text_line_width ?? 0} onChange={(e) => update('text_line_width', parseInt(e.target.value, 10) || 0)} />
                        </Field>
                        <Field label={t('settingsSections.fontSize')}>
                            <TextInput type="number" value={config.text_font_size ?? 0} onChange={(e) => update('text_font_size', parseInt(e.target.value, 10) || 0)} />
                        </Field>
                        <Field label={t('settingsSections.typingDelay')} help={t('settingsSections.secondsBetweenCharacters')}>
                            <TextInput type="number" step="0.01" value={config.typing_delay ?? 0} onChange={(e) => update('typing_delay', parseFloat(e.target.value))} />
                        </Field>
                        <Field label={t('settingsSections.minimumTimeOnScreen')} help={t('settingsSections.secondsAShortLineStays')}>
                            <TextInput type="number" step="0.1" value={config.text_min_duration ?? 2} onChange={(e) => update('text_min_duration', parseFloat(e.target.value))} />
                        </Field>
                    </div>
                </Group>
            )}

            {avatarBackend === 'png' && (
                <Group title={t('settingsSections.avatar')} description={t('settingsSections.oneImagePerMoodOne')}>
                    <Field label={t('settingsSections.drawnIn')} help={t('settingsSections.inTheBrowserSourceThe')}>
                        <ProviderChoice
                            value={stage.png_render || 'obs'}
                            onChange={(id) => updateStage('png_render', id)}
                            options={[
                                { id: 'obs', label: t('settingsSections.obsSource'), blurb: t('settingsSections.thePictureIsSwappedIn') },
                                { id: 'stage', label: t('settingsSections.browserSource'), blurb: t('settingsSections.thePageDrawsHerThe') },
                            ]}
                        />
                    </Field>
                    <Field label={t('settingsSections.imageFolder')}>
                        <TextInput value={config.png_dir || ''} onChange={(e) => update('png_dir', e.target.value)} className="font-mono" />
                    </Field>
                    {Object.entries(config.avatar_map || {}).map(([mood, paths]) => (
                        <div key={mood} className="rounded-b2 border border-line bg-fill p-3">
                            <p className="mb-2.5 font-mono text-[10px] uppercase tracking-wider text-dim">{moodText(mood)}</p>
                            <div className="grid gap-2.5 sm:grid-cols-2">
                                <Field label={t('settingsSections.idle')}>
                                    <TextInput value={paths.idle || ''} onChange={(e) => updateAvatar(mood, 'idle', e.target.value)} className="font-mono text-[11px]" />
                                </Field>
                                <Field label={t('common.talking')}>
                                    <TextInput value={paths.talking || ''} onChange={(e) => updateAvatar(mood, 'talking', e.target.value)} className="font-mono text-[11px]" />
                                </Field>
                                {pngInPage && (
                                    <>
                                        <Field label={t('settingsSections.mouthShutMidLine')} help={t('settingsSections.optionalWithoutItTheMouth')}>
                                            <TextInput value={paths.talking_closed || ''} onChange={(e) => updateAvatar(mood, 'talking_closed', e.target.value)} className="font-mono text-[11px]" />
                                        </Field>
                                        <Field label={t('settingsSections.blinking')} help={t('settingsSections.optionalShownForAMoment')}>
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

                    <Group title={t('settingsSections.howSheIsShown')} description={t('settingsSections.framingMotionAndTheClips')}>
                        <Field label={t('settingsSections.modelFile')} help={t('settingsSections.setByChoosingAModel')}>
                            <TextInput value={stage.model_path || ''} onChange={(e) => updateStage('model_path', e.target.value)} placeholder="data/models/AvatarSample_B.vrm" className="font-mono" />
                        </Field>
                        <Field label={t('settingsSections.light')} help={t('settingsSections.judgeItInThePreview')}>
                            <ProviderChoice
                                value={stage.light_preset || 'flat'}
                                onChange={(id) => updateStage('light_preset', id)}
                                options={[
                                    { id: 'flat', label: t('settingsSections.flat'), blurb: t('settingsSections.oneLightFromTheCamera') },
                                    { id: 'soft', label: t('settingsSections.soft'), blurb: t('settingsSections.aWarmKeyACool') },
                                    { id: 'studio', label: t('settingsSections.studio'), blurb: t('settingsSections.keyFillAndALight') },
                                ]}
                                columns={3}
                            />
                        </Field>
                        <Field label={t('settingsSections.framing')} help={t('settingsSections.computedFromTheHeadBone')}>
                            <ProviderChoice
                                value={stage.shot || 'bust'}
                                onChange={(id) => updateStage('shot', id)}
                                options={[
                                    { id: 'bust', label: t('settingsSections.bust'), blurb: t('settingsSections.headAndShoulders') },
                                    { id: 'half', label: t('settingsSections.half'), blurb: t('settingsSections.fromTheHipsUp') },
                                    { id: 'full', label: t('settingsSections.full'), blurb: t('settingsSections.allOfHer') },
                                ]}
                                columns={3}
                            />
                        </Field>
                        <div className="grid gap-3 sm:grid-cols-2">
                            <Field label={t('settingsSections.behavioursFolder')} help={t('settingsSections.theVrmaClipsSheCan')}>
                                <TextInput value={stage.clips_dir || ''} onChange={(e) => updateStage('clips_dir', e.target.value)} className="font-mono" />
                            </Field>
                            <Field label={t('settingsSections.lipSyncRate')} help={t('settingsSections.mouthUpdatesPerSecond')}>
                                <TextInput type="number" value={stage.lipsync_fps ?? 30} onChange={(e) => updateStage('lipsync_fps', parseInt(e.target.value, 10) || 30)} />
                            </Field>
                        </div>
                        <Field label={t('settingsSections.idleMotion')} help={t('settingsSections.theClipAlwaysPlayingUnder')}>
                            <Select value={stage.idle_clip || ''} onChange={(e) => updateStage('idle_clip', e.target.value)}>
                                <option value="">{t('settingsSections.stillPose')}</option>
                                {stage.idle_clip && !clips.some((c) => c.name === stage.idle_clip) && (
                                    <option value={stage.idle_clip}>{t('settingsSections.notInstalled', { idle_clip: stage.idle_clip })}</option>
                                )}
                                {clips.map((c) => (
                                    <option key={c.name} value={c.name}>{c.name}</option>
                                ))}
                            </Select>
                        </Field>
                    </Group>

                    <Group title={t('settingsSections.herFace')} description={t('settingsSections.howStronglyAMoodReads')}>
                        <Slider
                            label={t('settingsSections.expressionStrength')}
                            value={Number(stage.expression_intensity ?? 0.7)}
                            onChange={(v) => updateStage('expression_intensity', v)}
                            step={0.05}
                            format={(v) => `${Math.round(v * 100)}%`}
                        />
                        <Slider
                            label={t('settingsSections.lipSyncUnderAStrong')}
                            value={Number(stage.mouth_under_emotion ?? 0.5)}
                            onChange={(v) => updateStage('mouth_under_emotion', v)}
                            step={0.05}
                            format={(v) => `${Math.round(v * 100)}%`}
                        />
                        <CheckRow
                            checked={stage.face_blend_blink ?? true}
                            onChange={(v) => updateStage('face_blend_blink', v)}
                            title={t('settingsSections.softenBlinksUnderASmile')}
                            help={t('settingsSections.aFaceWhoseEyesAre')}
                        />
                    </Group>

                    <Group title={t('settingsSections.aBehaviourPerMood')} description={t('settingsSections.optionalLeaveOneEmptyAnd')}>
                        <MoodMap
                            moods={moods}
                            values={stage.mood_clips || {}}
                            onChange={(mood, value) => updateStageMap('mood_clips', mood, value)}
                            placeholder={t('settingsSections.wave')}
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
            title: t('settingsSections.howShePlays'),
            blurb: t('settingsSections.playingAndTalkingAtOnce'),
        },
    ];

    return (
        <>
            <GamePanel />

            <MinecraftSettings />

            <Group title={t('settingsSections.instructions')} description={t('settingsSections.leaveOneEmptyAndShe')}>
                {prompts.map(({ key, title, blurb }) => (
                    <div key={key} className="flex items-center justify-between gap-3 rounded-b2 border border-line bg-fill p-3">
                        <div className="min-w-0">
                            <p className="text-[12px] text-text">{title}</p>
                            <p className="mt-0.5 text-[11px] leading-snug text-faint">
                                {minecraft[key] ? t('settingsSections.rewrittenCharacters', { count: minecraft[key].length }) : blurb}
                            </p>
                        </div>
                        <Button size="sm" variant="outline" onClick={() => setEditing(key)}>{t('settingsSections.edit')}</Button>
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
    'consciousness', 'memory', 'social_memory', 'dream', 'affect', 'monologue',
];

export const SECTIONS = {
    personality: PersonalitySection,
    mind: MindSection,
    engine: EngineSection,
    voice: VoiceSection,
    hearing: HearingSection,
    tune: TuneSection,
    stream: StreamSection,
    world: WorldSection,
    ...Object.fromEntries(SCHEMA_DRIVEN.map((key) => [key, createSchemaSection(key)])),
};
