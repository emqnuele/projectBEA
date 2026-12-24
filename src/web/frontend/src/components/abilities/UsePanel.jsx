import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { AnimatePresence, motion } from 'framer-motion';
import { AlertTriangle, Check } from 'lucide-react';
import { api } from '../../api';
import { presetChanges } from '../../lib/abilities';
import { cn } from '../../lib/cn';
import { useToast } from '../../state/ToastProvider';
import { Glass } from '../glass/Glass';
import { Button, Segmented } from '../ui/controls';
import { Field, TextArea } from '../ui/fields';
import { t } from '../../i18n/index.js';
import { presetText, said } from '../../i18n/engine.js';
import { Rich } from '../../i18n/Rich';

/** What she is for: a starting point that sets the switches, and what they add up to now. */
export default function UsePanel({ use, skills, titleOf, onChanged }) {
    const [picked, setPicked] = useState(null);
    const [voice, setVoice] = useState('');
    const [busy, setBusy] = useState(false);
    const toast = useToast();

    const presets = use.presets.map(presetText);
    const preset = presets.find((p) => p.key === picked);

    const pick = (candidate) => {
        if (candidate.key === picked) {
            setPicked(null);
            return;
        }
        const now = use.current;
        setPicked(candidate.key);
        setVoice(now?.key === candidate.key ? now.voice : candidate.voices[0].key);
    };

    const apply = async () => {
        setBusy(true);
        try {
            const next = await api.applyPreset(preset.key, voice);
            setPicked(null);
            toast.success(t('usePanel.setUpAs', { label: preset.label }), t('usePanel.everySwitchBelowIsStill'));
            await onChanged(next);
        } catch (e) {
            toast.error(t('usePanel.nothingWasChanged'), e.message);
        } finally {
            setBusy(false);
        }
    };

    return (
        <Glass quiet className="grid gap-x-8 gap-y-5 rounded-b3 p-4 sm:p-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,20rem)]">
            <section aria-labelledby="use-title" className="min-w-0">
                <h1 id="use-title" className="font-display text-lg font-bold text-text">{t('usePanel.whatIsSheFor')}</h1>
                <p className="mt-1 max-w-prose text-[12px] leading-relaxed text-dim">
                    {t('usePanel.pickTheClosestOneAnd')}
                </p>

                <div className="mt-3.5 flex flex-wrap gap-2">
                    {presets.map((p) => {
                        const current = use.current?.key === p.key;
                        return (
                            <Button
                                key={p.key}
                                size="sm"
                                variant={picked === p.key ? 'primary' : 'outline'}
                                aria-pressed={picked === p.key}
                                onClick={() => pick(p)}
                            >
                                {current && <Check size={13} aria-label={t('usePanel.inUseNow')} style={{ color: picked === p.key ? undefined : 'var(--vital)' }} />}
                                {p.label}
                            </Button>
                        );
                    })}
                </div>

                <AnimatePresence initial={false}>
                    {preset && (
                        <motion.div
                            key="detail"
                            initial={{ height: 0, opacity: 0 }}
                            animate={{ height: 'auto', opacity: 1 }}
                            exit={{ height: 0, opacity: 0 }}
                            transition={{ duration: 0.2 }}
                            className="overflow-hidden"
                        >
                            <PresetDetail
                                preset={preset} voice={voice} onVoice={setVoice} busy={busy}
                                changes={presetChanges(preset, skills)} titleOf={titleOf} onApply={apply}
                            />
                        </motion.div>
                    )}
                </AnimatePresence>

                <Role key={use.role} saved={use.role} onChanged={onChanged} />
            </section>

            <section aria-labelledby="now-title" className="min-w-0 lg:border-l lg:border-line lg:pl-6">
                <h2 id="now-title" className="font-display text-[13px] font-semibold text-text">{t('usePanel.asSheIsSetUp')}</h2>
                <dl className="mt-2.5 space-y-2">
                    {use.where.map(({ key, where, what }) => (
                        <div key={key} className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-2 text-[12px]">
                            <dt className="text-faint">{said(where)}</dt>
                            <dd className="text-text">{said(what)}</dd>
                        </div>
                    ))}
                </dl>
                {use.warnings.length > 0 && (
                    <ul className="mt-4 space-y-2">
                        {use.warnings.map(({ key, text }) => (
                            <li key={key + text} className="flex gap-2 text-[12px] leading-snug text-dim">
                                <AlertTriangle size={14} className="mt-px shrink-0" style={{ color: 'var(--flux-err)' }} />
                                <span>
                                    {said(text)}
                                    {key === 'discord' && <>{' '}<Link to="/dashboard/skills/discord" className="font-semibold text-text underline underline-offset-2">{t('usePanel.showMeHow')}</Link></>}
                                </span>
                            </li>
                        ))}
                    </ul>
                )}
            </section>
        </Glass>
    );
}

function PresetDetail({ preset, voice, onVoice, changes, titleOf, busy, onApply }) {
    const list = (keys) => keys.map(titleOf).join(', ');
    return (
        <div className="mt-3 rounded-b2 border border-line bg-fill p-3.5">
            <p className="text-[12px] text-text">{preset.blurb}</p>
            {preset.voices.length > 1 && (
                <div className="mt-3 space-y-1.5">
                    <p className="text-[12px] text-dim">{t('usePanel.doesSheTalk')}</p>
                    <Segmented
                        size="sm"
                        value={voice}
                        onChange={onVoice}
                        className="flex-wrap"
                        options={preset.voices.map((v) => ({ value: v.key, label: v.label }))}
                    />
                </div>
            )}
            {(changes.on.length > 0 || changes.off.length > 0) && (
                <p className="mt-3 text-[12px] leading-relaxed text-dim">
                    {changes.on.length > 0 && <>{t('usePanel.turnsOn', { on: list(changes.on) })} </>}
                    {changes.off.length > 0 && <>{t('usePanel.turnsOff', { off: list(changes.off) })}</>}
                </p>
            )}
            <Button size="sm" variant="primary" className="mt-3.5" disabled={busy} onClick={onApply}>
                {t('usePanel.setUpAs', { label: preset.label })}
            </Button>
        </div>
    );
}

function Role({ saved, onChanged }) {
    const [role, setRole] = useState(saved);
    const [busy, setBusy] = useState(false);
    const toast = useToast();

    const save = async () => {
        setBusy(true);
        try {
            await api.savePersona({ role });
            toast.success(t('common.saved'));
            await onChanged();
        } catch (e) {
            toast.error(t('common.nothingWasSaved'), e.message);
        } finally {
            setBusy(false);
        }
    };

    return (
        <Field
            className={cn('mt-5 max-w-prose')}
            label={t('usePanel.inYourWords')}
            htmlFor="role"
            help={(
                <>
                    <Rich id="usePanel.sheReadsThisEveryTurn" tags={{ link: (text) => <Link to="/dashboard/settings/personality" className="underline hover:text-text">{text}</Link> }} />
                </>
            )}
        >
            <TextArea
                id="role"
                rows={3}
                maxLength={600}
                value={role}
                onChange={(e) => setRole(e.target.value)}
                placeholder={t('usePanel.youPlayMinecraftWithMy')}
            />
            {role.trim() !== saved.trim() && (
                <Button size="sm" variant="primary" disabled={busy} onClick={save}>{t('common.save')}</Button>
            )}
        </Field>
    );
}
