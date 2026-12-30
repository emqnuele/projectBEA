import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AnimatePresence } from 'framer-motion';
import { AlertTriangle, RotateCcw, Save } from 'lucide-react';
import { api, last, warm } from '../../api';
import { Glass, MotionGlass } from '../../components/glass/Glass';
import { Button, Switch } from '../../components/ui/controls';
import { CheckRow, Field, Select, Slider, StoredSecret, TextArea, TextInput } from '../../components/ui/fields';
import { Skeleton } from '../../components/ui/feedback';
import { shapeWarning, windowShape } from '../../lib/budget';
import { MASK, formPatch } from '../../lib/access';
import { compact } from '../../lib/format';
import { useToast } from '../../state/ToastProvider';
import { Group } from './parts';
import { MemoryModel } from './MemoryModel';
import { ScenePicker } from './ScenePicker';
import { SURFACE } from '../../lib/springs';
import { t } from '../../i18n/index.js';
import { optionText, sectionText } from '../../i18n/engine.js';
import { Rich } from '../../i18n/Rich';

/**
 * A settings screen the engine describes, rather than one written by hand.
 *
 * Every knob Bea has is declared once on the server; this renders whatever
 * comes back. Adding a setting is a line of Python — it shows up here typed,
 * explained and validated, instead of quietly living in config.json forever.
 */

// "channel: expected a number; nope: unknown setting" -> { channel, nope }
function fieldErrors(detail) {
    const out = {};
    String(detail || '').split(';').forEach((part) => {
        const [key, ...rest] = part.split(':');
        if (key && rest.length) out[key.trim()] = rest.join(':').trim();
    });
    return out;
}

function asList(value) {
    return Array.isArray(value) ? value.join(', ') : (value ?? '');
}

function Control({ setting, value, saved, fallback, onChange, error }) {
    const common = { id: setting.key, 'aria-invalid': error ? true : undefined };

    switch (setting.type) {
        case 'bool':
            return (
                <CheckRow
                    checked={value}
                    onChange={onChange}
                    title={setting.label}
                    help={setting.help}
                />
            );
        case 'secret':
            return (
                <StoredSecret
                    {...common}
                    value={value}
                    stored={saved === MASK}
                    placeholder={t('settingsSchema.notSet')}
                    onChange={(next) => onChange(next ?? saved ?? '')}
                />
            );
        case 'select':
            return (
                <Select {...common} value={value ?? ''} onChange={(e) => onChange(e.target.value)}>
                    {(setting.options || []).map((option) => (
                        <option key={option} value={option}>{optionText(option)}</option>
                    ))}
                </Select>
            );
        case 'float':
            return (
                <Slider
                    label={setting.label}
                    value={Number(value ?? setting.default ?? 0)}
                    min={setting.min ?? 0}
                    max={setting.max ?? 1}
                    step={0.05}
                    onChange={onChange}
                    format={(v) => v.toFixed(2)}
                />
            );
        case 'int':
            if (setting.ui === 'slider') {
                return (
                    <Slider
                        label={setting.label}
                        value={Number(value ?? setting.default ?? 0)}
                        min={setting.min ?? 0}
                        max={setting.max ?? 100}
                        step={setting.step ?? 1}
                        onChange={(v) => onChange(Math.round(v))}
                        format={compact}
                    />
                );
            }
            return (
                <TextInput
                    {...common}
                    type="number"
                    inputMode="numeric"
                    min={setting.min ?? undefined}
                    max={setting.max ?? undefined}
                    value={value ?? ''}
                    onChange={(e) => onChange(e.target.value)}
                    className="tnum font-mono"
                />
            );
        case 'list':
            if (setting.ui === 'scenes') {
                return <ScenePicker id={setting.key} value={value} onChange={onChange} />;
            }
            return (
                <TextInput
                    {...common}
                    value={asList(value)}
                    placeholder={fallback ? t('settingsSchema.emptyUses', { fallback }) : t('settingsSchema.commaSeparated')}
                    onChange={(e) => onChange(e.target.value)}
                />
            );
        default:
            if (setting.ui === 'textarea') {
                return (
                    <TextArea
                        {...common}
                        rows={3}
                        maxLength={2000}
                        value={value ?? ''}
                        placeholder={t('settingsSchema.nothingSheGoesByHer')}
                        onChange={(e) => onChange(e.target.value)}
                    />
                );
            }
            return (
                <TextInput
                    {...common}
                    value={value ?? ''}
                    onChange={(e) => onChange(e.target.value)}
                />
            );
    }
}

/** The on/off switch is not a field: it starts and stops a live connection. */
const CONNECTION = {
    get on() { return t('settingsSchema.sheIsConnectedAndReading'); },
    get off() { return t('settingsSchema.nothingIsConnectedTurnIt'); },
};

const SWITCH_HELP = {
    speak: {
        get on() { return t('settingsSchema.sheCanBeHeardWherever'); },
        get off() { return t('settingsSchema.sheNeverTalksOutLoud'); },
    },
    monologue: {
        get on() { return t('settingsSchema.sheBreaksALongSilence'); },
        get off() { return t('settingsSchema.aSilenceStaysASilence'); },
    },
    social_memory: {
        get on() { return t('settingsSchema.sheKnowsWhoIsWho'); },
        get off() { return t('settingsSchema.everybodyIsAStrangerWhat'); },
    },
};

function LiveSwitch({ label, checked, onChange, busy, help = CONNECTION }) {
    return (
        <Glass quiet className="mb-2.5 flex items-center justify-between gap-4 rounded-b3 p-4 sm:p-5">
            <div className="min-w-0">
                <h2 className="font-display text-[13px] font-semibold text-text">
                    {checked ? t('settingsSchema.isOn', { label }) : t('settingsSchema.isOff', { label })}
                </h2>
                <p className="mt-1 text-[12px] leading-snug text-faint">
                    {checked ? help.on : help.off}
                </p>
            </div>
            <Switch checked={checked} onChange={onChange} label={label} disabled={busy} />
        </Glass>
    );
}

export function createSchemaSection(sectionKey) {
    function SchemaSection() {
        const [described, setSchema] = useState(() => last(() => api.settingsSection(sectionKey)) ?? null);
        const schema = described && sectionText(described);
        const [values, setValues] = useState(described?.values ?? {});
        const [saved, setSaved] = useState(() => (described ? JSON.stringify(described.values) : ''));
        const [errors, setErrors] = useState({});
        const [saving, setSaving] = useState(false);
        const toast = useToast();
        const mounted = useRef(true);
        // edited since the last save: the form is drawn before the fresh answer lands on it
        const touched = useRef({});

        const load = useCallback(async () => {
            try {
                const data = await api.settingsSection(sectionKey);
                if (!mounted.current) return;
                setSchema(data);
                setValues({ ...data.values, ...touched.current });
                setSaved(JSON.stringify(data.values));
                setErrors({});
            } catch (e) {
                toast.error(t('settingsSchema.couldNotReadTheseSettings'), e.message);
            }
        }, [toast]);

        useEffect(() => {
            mounted.current = true;
            load();
            return () => { mounted.current = false; };
        }, [load]);

        const dirty = useMemo(
            () => Boolean(saved && JSON.stringify(values) !== saved),
            [values, saved],
        );

        const set = (key, value) => {
            touched.current[key] = value;
            setValues((prev) => ({ ...prev, [key]: value }));
            setErrors((prev) => (prev[key] ? { ...prev, [key]: undefined } : prev));
        };

        const persist = async (patch) => {
            setSaving(true);
            try {
                const result = await api.saveSettings(sectionKey, patch);
                const next = { ...values, ...patch };
                touched.current = {};
                setValues(next);
                setSaved(JSON.stringify(next));
                setErrors({});
                if (result.restart_required) {
                    toast.info(t('settingsSchema.savedRestartToApply'), t('settingsSchema.someOfThisOnlyTakes'));
                } else {
                    toast.success(t('common.saved'), t('settingsSchema.sheIsAlreadyUsingIt'));
                }
                // a secret comes back masked, and the switch may have started a
                // connection: read the truth rather than assume it
                await load();
                return true;
            } catch (e) {
                const mapped = fieldErrors(e.message);
                if (Object.keys(mapped).length) {
                    setErrors(mapped);
                    toast.error(t('common.nothingWasSaved'), t('settingsSchema.checkTheFieldsMarkedBelow'));
                } else {
                    toast.error(t('common.nothingWasSaved'), e.message);
                }
                return false;
            } finally {
                setSaving(false);
            }
        };

        const save = () => persist(formPatch(schema.settings, values, JSON.parse(saved)));

        const discard = () => {
            touched.current = {};
            setValues(JSON.parse(saved));
            setErrors({});
        };

        if (!schema) {
            return (
                <div className="space-y-3">
                    <Skeleton className="h-20" />
                    <Skeleton className="h-52" />
                </div>
            );
        }

        const savedValues = JSON.parse(saved);
        const toggle = schema.toggleable ? schema.settings.find((s) => s.key === 'enabled') : null;
        const fields = schema.settings.filter((s) => s !== toggle);
        const plain = fields.filter((s) => !s.advanced);
        const advanced = fields.filter((s) => s.advanced);
        // an error inside the folded section is invisible while it stays
        // folded, so a refused save would point at nothing: open it instead
        const advancedHasError = advanced.some((s) => errors[s.key]);
        const needsRestart = fields.some((s) => s.restart && s.ui !== 'memory_model' && errors[s.key] === undefined);

        // a control that carries its own label is not wrapped in a Field, or
        // the label is drawn twice
        const selfLabelled = (s) => s.type === 'bool' || s.type === 'float' || s.ui === 'slider';

        const renderField = (setting) => (
            setting.ui === 'memory_model' ? <MemoryModel key={setting.key} /> : selfLabelled(setting) ? (
                <div key={setting.key} className="space-y-1.5">
                    <Control
                        setting={setting}
                        value={values[setting.key]}
                        saved={savedValues[setting.key]}
                        fallback={schema.fallbacks?.[setting.key]}
                        onChange={(v) => set(setting.key, v)}
                        error={errors[setting.key]}
                    />
                    {setting.derives?.length > 0 && (
                        <DerivedShape
                            setting={setting}
                            ceiling={values[setting.key]}
                            values={values}
                        />
                    )}
                    {setting.type !== 'bool' && (
                        <p className="text-[12px] leading-snug text-faint">{setting.help}</p>
                    )}
                    {errors[setting.key] && <FieldError text={errors[setting.key]} />}
                </div>
            ) : (
                <Field
                    key={setting.key}
                    label={setting.label}
                    htmlFor={setting.key}
                    help={setting.help}
                    error={errors[setting.key]}
                    action={setting.restart ? <RestartTag /> : null}
                >
                    <Control
                        setting={setting}
                        value={values[setting.key]}
                        saved={savedValues[setting.key]}
                        fallback={schema.fallbacks?.[setting.key]}
                        onChange={(v) => set(setting.key, v)}
                        error={errors[setting.key]}
                    />
                </Field>
            )
        );

        return (
            <>
                {toggle && (
                    <LiveSwitch
                        help={SWITCH_HELP[sectionKey]}
                        label={schema.label}
                        checked={Boolean(values.enabled)}
                        busy={saving}
                        onChange={(next) => persist({ enabled: next })}
                    />
                )}

                <Group description={schema.blurb}>
                    {plain.map(renderField)}
                </Group>

                {advanced.length > 0 && (
                    <details className="group mt-2.5" open={advancedHasError ? true : undefined}>
                        <summary className="cursor-pointer list-none px-1 eyebrow text-faint transition-colors hover:text-dim">
                            {t('settingsSchema.advancedMore', { count: advanced.length })}
                        </summary>
                        <div className="mt-2.5">
                            <Group
                                title={t('settingsSchema.advanced')}
                                description={t('settingsSchema.manualOverridesForTheSlider')}
                            >
                                {advanced.map(renderField)}
                            </Group>
                        </div>
                    </details>
                )}

                {needsRestart && (
                    <p className="px-1 text-[12px] leading-snug text-faint">
                        <Rich id="settingsSchema.fieldsMarkedRestartOnlyTake" tags={{ span: (text) => <span className="font-mono uppercase tracking-wider">{text}</span> }} />
                    </p>
                )}

                <AnimatePresence>
                    {dirty && (
                        <div className="pointer-events-none fixed inset-x-0 bottom-4 z-40 flex justify-center px-4">
                            <MotionGlass
                                material="thick"
                                initial={{ opacity: 0, y: 20 }}
                                animate={{ opacity: 1, y: 0 }}
                                exit={{ opacity: 0, y: 20 }}
                                transition={SURFACE}
                                className="pointer-events-auto flex items-center gap-3 rounded-full py-2 pl-5 pr-2"
                            >
                                <span className="text-[13px] text-dim">{t('common.unsavedChanges')}</span>
                                <Button variant="ghost" size="sm" onClick={discard}>
                                    <RotateCcw size={13} /> {t('common.discard')}
                                </Button>
                                <Button variant="primary" size="sm" onClick={save} loading={saving}>
                                    <Save size={13} /> {t('common.save')}
                                </Button>
                            </MotionGlass>
                        </div>
                    )}
                </AnimatePresence>
            </>
        );
    }

    SchemaSection.displayName = `SchemaSection(${sectionKey})`;
    SchemaSection.sendFor = () => warm(() => api.settingsSection(sectionKey));
    return SchemaSection;
}

/**
 * What the number above it works out to everywhere else.
 *
 * Without this the slider is a single opaque figure: the one that decides how
 * much she actually keeps is the handoff trigger, and it moves with the
 * ceiling rather than being the ceiling. A value pinned in Advanced says so
 * here, so a slider that is only moving part of the window cannot look like
 * it is moving all of it.
 */
function DerivedShape({ setting, ceiling, values }) {
    const shape = windowShape(Number(ceiling ?? setting.default ?? 0), setting.derives, values);
    const warning = shapeWarning(Number(ceiling ?? setting.default ?? 0), setting.derives, values);
    const labelOf = (key, fallback) => {
        const found = shape.find((d) => d.key === key)?.label ?? fallback;
        return found.charAt(0).toUpperCase() + found.slice(1);
    };
    return (
        <div className="space-y-1 px-0.5">
            <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[12px] text-faint">
                {shape.map(({ key, label, tokens, pinned }) => (
                    <span key={key}>
                        {label}{' '}
                        <span className="tnum font-mono text-dim">{compact(tokens)}</span>
                        {pinned && <span className="ml-1 uppercase tracking-wider">{t('settingsSchema.pinned')}</span>}
                    </span>
                ))}
            </p>
            {warning && (
                <p className="flex items-center gap-1.5 text-[12px]" style={{ color: 'var(--flux-err)' }}>
                    <AlertTriangle size={11} className="shrink-0" />
                    {t('settingsSchema.everyTurnWouldRecap', {
                        first: labelOf('handoff_trigger_tokens', 'recap'), trigger: compact(warning.trigger),
                        second: labelOf('hot_tokens', 'hot').toLowerCase(), hot: compact(warning.hot),
                    })}
                </p>
            )}
        </div>
    );
}

function FieldError({ text }) {
    return (
        <p className="flex items-center gap-1.5 text-[12px]" style={{ color: 'var(--flux-err)' }}>
            <AlertTriangle size={11} className="shrink-0" />
            {text}
        </p>
    );
}

function RestartTag() {
    return <span className="eyebrow text-faint">{t('settingsSchema.restart')}</span>;
}
