import React, { useEffect, useRef, useState } from 'react';
import { AlertTriangle, Eye, MessageCircle, X } from 'lucide-react';
import { api, last } from '../../api';
import { testEnvelope } from '../../lib/testLine';
import { Group } from './parts';
import { Button, IconButton, Segmented } from '../../components/ui/controls';
import { STAGE_FRAME } from '../../lib/stageFrame';
import { moodText } from '../../i18n/engine.js';
import { t } from '../../i18n/index.js';
import { Rich } from '../../i18n/Rich';

/**
 * What the audience will actually see, without opening OBS.
 *
 * For the 3D model the preview is not a mock-up of the browser source: it *is*
 * the browser source, in an iframe. There is no second renderer to keep in
 * sync, and what you approve here is exactly what OBS gets.
 */

const STATES = [
    { value: 'idle', get label() { return t('settingsStagePreview.idle'); } },
    { value: 'talking', get label() { return t('common.talking'); } },
];

// the alpha checkerboard: whatever is drawn over this is what OBS composites,
// and everything else the panel is standing in for
const CHECKS = {
    backgroundColor: 'var(--bg-sunken)',
    backgroundImage: [
        'linear-gradient(45deg, var(--fill-3) 25%, transparent 25%)',
        'linear-gradient(-45deg, var(--fill-3) 25%, transparent 25%)',
        'linear-gradient(45deg, transparent 75%, var(--fill-3) 75%)',
        'linear-gradient(-45deg, transparent 75%, var(--fill-3) 75%)',
    ].join(', '),
    backgroundSize: '18px 18px',
    backgroundPosition: '0 0, 0 9px, 9px -9px, -9px 0',
};

function Frame({ children, tall }) {
    return (
        <div
            className="grid place-items-center overflow-hidden rounded-b2 border border-line"
            style={{ ...CHECKS, minHeight: tall ? 420 : 260 }}
        >
            {children}
        </div>
    );
}

function Empty({ icon: Icon = Eye, children }) {
    return (
        <div className="flex max-w-xs flex-col items-center gap-2 p-6 text-center">
            <Icon size={18} className="text-faint" />
            <p className="text-[13px] leading-relaxed text-dim">{children}</p>
        </div>
    );
}

function PngPreview({ map }) {
    const moods = Object.keys(map);
    const [mood, setMood] = useState(moods[0] || 'neutral');
    const [state, setState] = useState('idle');
    const [missing, setMissing] = useState(false);

    // the mapped path rides along so the url changes when the mapping does:
    // the engine serves the same address either way, and the browser caches it
    const file = map[mood]?.[state] || '';
    const src = `/stage/preview?mood=${encodeURIComponent(mood)}`
        + `&state=${state}&file=${encodeURIComponent(file)}`;
    useEffect(() => setMissing(false), [src]);

    return (
        <>
            <div className="flex flex-wrap items-center gap-2">
                <Segmented
                    value={mood}
                    onChange={setMood}
                    options={moods.map((m) => ({ value: m, label: moodText(m) }))}
                    size="sm"
                />
                <div className="ml-auto">
                    <Segmented
                        value={state}
                        onChange={setState}
                        options={STATES}
                        size="sm"
                    />
                </div>
            </div>
            <Frame>
                {missing ? (
                    <Empty icon={AlertTriangle}>
                        <Rich id="settingsStagePreview.nothingIsMappedForOr" values={{ mood: moodText(mood), state: STATES.find((s) => s.value === state).label }} tags={{ span: (text) => <span className="font-mono text-text">{text}</span> }} />
                    </Empty>
                ) : (
                    <img
                        key={src}
                        src={src}
                        alt={`${moodText(mood)}, ${STATES.find((s) => s.value === state).label}`}
                        className="max-h-[380px] w-auto object-contain"
                        onError={() => setMissing(true)}
                    />
                )}
            </Frame>
        </>
    );
}

const TRY_STATES = [
    { value: 'idle', get label() { return t('settingsStagePreview.idle'); } },
    { value: 'listening', get label() { return t('common.listening'); } },
    { value: 'thinking', get label() { return t('common.thinking'); } },
    { value: 'talking', get label() { return t('common.talking'); } },
    { value: 'sleeping', get label() { return t('settingsStagePreview.asleep'); } },
];

// the settings the preview wears before they are saved, so a slider can be judged by eye
const LOOK_KEYS = ['shot', 'background', 'light_preset', 'idle_clip', 'state_clips', 'expression_intensity',
    'face_blend_blink', 'mouth_under_emotion'];

function TryPanel({ frame, stage, gestures }) {
    const [ready, setReady] = useState(false);
    const [moods, setMoods] = useState(() => last(() => api.stageMoods()) ?? {});
    const [mood, setMood] = useState('neutral');
    const [state, setState] = useState('idle');
    const lineTimer = useRef(null);

    const post = (message) => {
        frame.current?.contentWindow?.postMessage({ type: 'bea-preview', ...message }, window.location.origin);
    };

    useEffect(() => {
        api.stageMoods().then(setMoods).catch(() => setMoods({}));
        const onMessage = (event) => {
            if (event.origin === window.location.origin && event.data?.type === 'bea-preview-ready') setReady(Boolean(event.data.ok));
        };
        window.addEventListener('message', onMessage);
        return () => {
            window.removeEventListener('message', onMessage);
            clearTimeout(lineTimer.current);
        };
    }, []);

    const look = JSON.stringify(Object.fromEntries(LOOK_KEYS.map((k) => [k, stage[k]])));
    useEffect(() => {
        if (!ready) return;
        frame.current?.contentWindow?.postMessage({ type: 'bea-preview', look: JSON.parse(look) }, window.location.origin);
    }, [ready, look, frame]);

    const wear = (name) => {
        setMood(name);
        post({ patch: { mood: name, expressions: moods[name] } });
    };
    const become = (name) => {
        setState(name);
        post({ patch: { state: name } });
    };
    const sayTestLine = () => {
        const fps = 30;
        const frames = testEnvelope(3, fps);
        clearTimeout(lineTimer.current);
        post({ patch: { state: 'talking' } });
        post({ patch: { envelope: frames, envelope_fps: fps } });
        lineTimer.current = setTimeout(() => post({ patch: { state } }), (frames.length / fps) * 1000);
    };

    if (!ready) return <p className="text-[12px] text-faint">{t('settingsStagePreview.loadingTheModelIntoThe')}</p>;
    return (
        <div className="space-y-2.5">
            <div className="flex flex-wrap items-center gap-2">
                <Segmented value={state} onChange={become} options={TRY_STATES} size="sm" />
                <Button size="sm" variant="outline" onClick={sayTestLine}>
                    <MessageCircle size={13} /> {t('settingsStagePreview.sayATestLine')}
                </Button>
            </div>
            <div className="flex flex-wrap gap-1.5">
                {Object.keys(moods).map((name) => (
                    <Button key={name} size="sm" variant={name === mood ? 'vital' : 'ghost'} onClick={() => wear(name)}>
                        {moodText(name)}
                    </Button>
                ))}
            </div>
            {gestures.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                    {gestures.map((name) => (
                        <Button key={name} size="sm" variant="outline" onClick={() => post({ patch: { perform: name } })}>
                            {name}
                        </Button>
                    ))}
                </div>
            )}
            <p className="text-[12px] leading-snug text-faint">
                {t('settingsStagePreview.onlyThisPreviewChangesThe')}
            </p>
        </div>
    );
}

function ModelPreview({ hasModel, modelPath, previewId, onStopPreview, stage, gestures }) {
    const [trying, setTrying] = useState(false);
    const frame = useRef(null);
    const target = previewId || (trying ? 'active' : null);

    if (!hasModel && !previewId) {
        return (
            <Frame>
                <Empty>
                    <Rich id="settingsStagePreview.chooseAModelInThe" tags={{ span: (text) => <span className="font-mono text-text">{text}</span> }} />
                </Empty>
            </Frame>
        );
    }
    return (
        <>
            <div className="flex flex-wrap items-center gap-2">
                {previewId ? (
                    <>
                        <p className="min-w-0 flex-1 truncate text-[12px] text-dim">
                            <Rich id="settingsStagePreview.previewingNotOnStage" values={{ previewId }} tags={{ span: (text) => <span className="font-mono text-text">{text}</span> }} />
                        </p>
                        <IconButton size="sm" label={t('settingsStagePreview.closeThePreview')} onClick={onStopPreview}><X size={14} /></IconButton>
                    </>
                ) : (
                    <Segmented
                        value={trying ? 'try' : 'live'}
                        onChange={(v) => setTrying(v === 'try')}
                        options={[{ value: 'live', label: t('settingsStagePreview.whatTheStreamSees') }, { value: 'try', label: t('settingsStagePreview.tryThingsOn') }]}
                        size="sm"
                    />
                )}
            </div>
            {/* the page paints nothing but her, so the iframe must not lay its own opaque white underneath it */}
            <div className="overflow-hidden rounded-b2 border border-line" style={CHECKS}>
                <iframe
                    ref={frame}
                    key={`${target || 'live'}:${modelPath}`}
                    title={target ? t('settingsStagePreview.modelPreview') : t('settingsStagePreview.theBrowserSource')}
                    src={target ? `/stage?hud=0&preview=${encodeURIComponent(target)}` : '/stage?hud=0'}
                    className="block h-[420px] w-full border-0"
                    style={STAGE_FRAME}
                />
            </div>
            {target ? (
                <TryPanel key={target} frame={frame} stage={stage} gestures={gestures} />
            ) : (
                <p className="text-[12px] leading-snug text-faint">
                    {t('settingsStagePreview.thisIsTheBrowserSource')}
                </p>
            )}
        </>
    );
}

function VtsPreview({ status }) {
    return (
        <Frame>
            <Empty>
                {status?.ok
                    ? <Rich id="settingsStagePreview.connectedTo" values={{ model: status.model || 'VTube Studio' }} tags={{ span: (text) => <span className="font-mono text-text">{text}</span> }} />
                    : <><Rich id="settingsStagePreview.vtubeStudioRendersInIts" tags={{ span: (text) => <span className="font-mono text-text">{text}</span> }} /></>}
            </Empty>
        </Frame>
    );
}

export function StagePreview({ config, vtsStatus, previewId, onStopPreview, gestures = [] }) {
    const stage = config.stage || {};
    const backend = stage.avatar_backend || 'png';

    return (
        <Group title={t('settingsStagePreview.preview')} description={t('settingsStagePreview.whatTheStreamSeesBefore')}>
            {backend === 'png' && <PngPreview map={config.avatar_map || {}} />}
            {backend === 'model' && (
                <ModelPreview
                    hasModel={Boolean(stage.model_path)}
                    modelPath={stage.model_path}
                    previewId={previewId}
                    onStopPreview={onStopPreview}
                    stage={stage}
                    gestures={gestures}
                />
            )}
            {backend === 'vtube_studio' && <VtsPreview status={vtsStatus} />}
        </Group>
    );
}
