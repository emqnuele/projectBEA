import React from 'react';
import { Check, Moon, RotateCcw, Sun } from 'lucide-react';
import { DEFAULTS } from '../../lib/appearance';
import { useAppearance } from '../../state/AppearanceProvider';
import { Glass } from '../../components/glass/Glass';
import { Button, Segmented, Switch } from '../../components/ui/controls';
import { Slider } from '../../components/ui/fields';
import { Group } from './parts';
import { t } from '../../i18n/index.js';

const CONTROLS = [
    {
        key: 'refraction', get label() { return t('settingsAppearance.refraction'); }, min: 0, max: 120, step: 1,
        get help() { return t('settingsAppearance.howFarTheBackdropBends'); },
        format: (v) => `${Math.round(v)}`,
    },
    {
        key: 'dispersion', get label() { return t('settingsAppearance.dispersion'); }, min: 0, max: 80, step: 1,
        get help() { return t('settingsAppearance.theRainbowFringeAtThe'); },
        format: (v) => `${Math.round(v)}`,
    },
    {
        key: 'frost', get label() { return t('settingsAppearance.frost'); }, min: 0, max: 48, step: 1,
        get help() { return t('settingsAppearance.blurBehindTheSurface'); },
        format: (v) => `${Math.round(v)}px`,
    },
    {
        key: 'splay', get label() { return t('settingsAppearance.splay'); }, min: 0, max: 0.95, step: 0.01,
        get help() { return t('settingsAppearance.howFarInFromThe'); },
        format: (v) => `${Math.round(v * 100)}%`,
    },
    {
        key: 'light', get label() { return t('settingsAppearance.light'); }, min: 0, max: 1.4, step: 0.02,
        get help() { return t('settingsAppearance.theSpecularRimThatMakes'); },
        format: (v) => v.toFixed(2),
    },
    {
        key: 'depth', get label() { return t('settingsAppearance.depth'); }, min: 0, max: 2.2, step: 0.05,
        get help() { return t('settingsAppearance.howFarTheSurfaceFloats'); },
        format: (v) => v.toFixed(2),
    },
    {
        key: 'saturate', get label() { return t('settingsAppearance.colourLift'); }, min: 0.6, max: 2.4, step: 0.05,
        get help() { return t('settingsAppearance.howMuchColourTheSurface'); },
        format: (v) => v.toFixed(2),
    },
];

// no orange: the room reads as an instrument, not as a brand
const PRESETS = [
    ['#3d7dff', 'blue'],
    ['#39c2e6', 'ice'],
    ['#6f6bff', 'indigo'],
    ['#a56bff', 'violet'],
    ['#2fc98d', 'emerald'],
    ['#ff5c86', 'rose'],
    ['#c8c8d2', 'graphite'],
];

const LADDER = [
    ['speech', 'var(--flux-out)'],
    ['thought', 'var(--flux-think)'],
    ['action', 'var(--flux-act)'],
    ['perception', 'var(--flux-in)'],
    ['ignored', 'var(--flux-mute)'],
    ['failure', 'var(--flux-err)'],
];

function AccentPicker({ value, onChange }) {
    const custom = !PRESETS.some(([hex]) => hex.toLowerCase() === value.toLowerCase());

    return (
        <div className="flex flex-wrap items-center gap-2">
            {PRESETS.map(([hex, name]) => {
                const active = hex.toLowerCase() === value.toLowerCase();
                return (
                    <button
                        key={hex}
                        type="button"
                        onClick={() => onChange(hex)}
                        title={t(`settingsAppearance.colours.${name}`)}
                        aria-label={t(`settingsAppearance.colours.${name}`)}
                        aria-pressed={active}
                        className="grid h-8 w-8 place-items-center rounded-full border transition-transform hover:scale-110"
                        style={{
                            background: hex,
                            borderColor: active ? 'var(--text)' : 'transparent',
                            boxShadow: active ? '0 0 0 2px var(--bg), 0 0 0 3px var(--text)' : 'none',
                        }}
                    >
                        {active && <Check size={13} strokeWidth={3} style={{ color: '#0b0b0d' }} />}
                    </button>
                );
            })}

            <label
                className="ml-1 flex cursor-pointer items-center gap-2 rounded-full border border-line px-3 py-1.5 text-[12px] font-medium text-dim transition-colors hover:border-line-strong hover:text-text"
                title={t('settingsAppearance.pickAnyColour')}
            >
                <span
                    className="h-3.5 w-3.5 rounded-full border border-line"
                    style={{ background: custom ? value : 'transparent' }}
                />
                {custom ? value.toUpperCase() : t('settingsAppearance.custom')}
                <input
                    type="color"
                    value={value}
                    onChange={(e) => onChange(e.target.value)}
                    aria-label={t('settingsAppearance.customAccentColour')}
                    className="h-0 w-0 opacity-0"
                />
            </label>
        </div>
    );
}

/** Everything else is derived from it, so the ladder always stays coherent. */
function AccentLadder() {
    return (
        <div className="flex flex-wrap gap-x-4 gap-y-2 rounded-b2 border border-line bg-fill p-3">
            {LADDER.map(([name, color]) => (
                <span key={name} className="flex items-center gap-1.5 text-[12px] text-dim">
                    <span className="h-2.5 w-2.5 rounded-full" style={{ background: color }} />
                    {t(`settingsAppearance.ladder.${name}`)}
                </span>
            ))}
        </div>
    );
}

export function AppearanceSection() {
    const { settings, set, reset } = useAppearance();

    return (
        <>
            <Group title={t('settingsAppearance.theme')} description={t('settingsAppearance.darkIsTheDefaultThis')}>
                <Segmented
                    value={settings.theme}
                    onChange={(value) => set('theme', value)}
                    options={[
                        { value: 'dark', label: t('settingsAppearance.dark'), icon: <Moon size={12} /> },
                        { value: 'light', label: t('settingsAppearance.lightTheme'), icon: <Sun size={12} /> },
                    ]}
                />
            </Group>

            <Group
                title={t('settingsAppearance.accent')}
                description={t('settingsAppearance.theRoomIsBlackAnd')}
            >
                <AccentPicker value={settings.accent} onChange={(value) => set('accent', value)} />
                <AccentLadder />
            </Group>

            <Group
                title={t('settingsAppearance.liquidGlass')}
                description={t('settingsAppearance.everySurfaceInTheRoom')}
            >
                <div className="flex items-center justify-between gap-4 rounded-b2 border border-line bg-fill p-3">
                    <span>
                        <span className="block text-[13px] font-medium text-text">{t('settingsAppearance.refractTheBackdrop')}</span>
                        <span className="mt-0.5 block text-[12px] leading-snug text-faint">
                            {t('settingsAppearance.turnThisOffOnA')}
                        </span>
                    </span>
                    <Switch
                        checked={settings.glass}
                        onChange={(value) => set('glass', value)}
                        label={t('settingsAppearance.refractTheBackdrop')}
                    />
                </div>

                <Preview />

                <div className={settings.glass ? '' : 'pointer-events-none opacity-40'}>
                    <div className="grid gap-x-6 gap-y-4 sm:grid-cols-2">
                        {CONTROLS.map((control) => (
                            <div key={control.key}>
                                <Slider
                                    label={control.label}
                                    value={settings[control.key]}
                                    onChange={(value) => set(control.key, value)}
                                    min={control.min}
                                    max={control.max}
                                    step={control.step}
                                    format={control.format}
                                />
                                <p className="mt-1 text-[12px] leading-snug text-faint">{control.help}</p>
                            </div>
                        ))}
                    </div>
                </div>
            </Group>

            <Group title={t('settingsAppearance.ground')} description={t('settingsAppearance.glassNeedsSomethingBehind')}>
                <div className="flex items-center justify-between gap-4 rounded-b2 border border-line bg-fill p-3">
                    <span>
                        <span className="block text-[13px] font-medium text-text">{t('settingsAppearance.silkBackdrop')}</span>
                        <span className="mt-0.5 block text-[12px] leading-snug text-faint">
                            {t('settingsAppearance.foldsOfSilkMovingSlowly')}
                        </span>
                    </span>
                    <Switch
                        checked={settings.backdrop}
                        onChange={(value) => set('backdrop', value)}
                        label={t('settingsAppearance.silkBackdrop')}
                    />
                </div>
                <p className="text-[12px] leading-snug text-faint">
                    {t('settingsAppearance.motionIsDroppedAutomatically')}
                </p>
            </Group>

            <div className="flex justify-end">
                <Button
                    variant="ghost"
                    size="sm"
                    onClick={reset}
                    disabled={CONTROLS.every((c) => settings[c.key] === DEFAULTS[c.key])
                        && settings.theme === DEFAULTS.theme
                        && settings.accent === DEFAULTS.accent
                        && settings.backdrop === DEFAULTS.backdrop
                        && settings.glass === DEFAULTS.glass}
                >
                    <RotateCcw size={13} /> {t('settingsAppearance.backToTheDefaults')}
                </Button>
            </div>
        </>
    );
}

/** A deliberately busy ground, so a change to any slider is actually visible. */
function Preview() {
    return (
        <div className="relative h-56 overflow-hidden rounded-b3 border border-line">
            <div
                className="absolute inset-0"
                style={{
                    background:
                        'radial-gradient(circle at 22% 30%, var(--accent) 0%, transparent 44%),' +
                        'radial-gradient(circle at 78% 68%, var(--text) 0%, transparent 40%),' +
                        'radial-gradient(circle at 55% 12%, var(--cognition) 0%, transparent 36%),' +
                        'var(--bg-sunken)',
                }}
            />
            <div
                className="absolute inset-0 opacity-45"
                style={{
                    backgroundImage:
                        'repeating-linear-gradient(90deg, transparent 0 11px, rgb(255 255 255 / 22%) 11px 12px),' +
                        'repeating-linear-gradient(0deg, transparent 0 11px, rgb(255 255 255 / 22%) 11px 12px)',
                }}
            />
            <Glass className="absolute inset-x-1/4 inset-y-12 grid place-items-center rounded-b3">
                <p className="font-display text-sm font-semibold text-text">{t('settingsAppearance.liquidGlass')}</p>
            </Glass>
        </div>
    );
}
