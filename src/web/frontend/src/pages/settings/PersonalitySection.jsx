import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AnimatePresence } from 'framer-motion';
import { RotateCcw, Save, Sparkles } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { api, last } from '../../api';
import { Glass, MotionGlass } from '../../components/glass/Glass';
import { Button } from '../../components/ui/controls';
import { Field, TextArea, TextInput } from '../../components/ui/fields';
import { Skeleton } from '../../components/ui/feedback';
import { RefineBox } from '../../components/RefineBox';
import { useBrain } from '../../state/BrainProvider';
import { useToast } from '../../state/ToastProvider';
import { Group } from './parts';
import { SURFACE } from '../../lib/springs';
import { t } from '../../i18n/index.js';
import { Rich } from '../../i18n/Rich';

const PRONOUN_PRESETS = ['she/her', 'he/him', 'they/them/their', 'lei/lei'];

const draftOf = (persona) => ({
    name: persona.name,
    pronouns: persona.pronouns,
    owner: persona.owner,
    soul: persona.soul,
    trigger_words: (persona.derived_triggers ? [] : persona.trigger_words).join(', '),
});

/**
 * Who she is.
 *
 * Two different things on one screen, on purpose. The name and the pronouns are
 * structured — six other parts of the engine read them, so they live in config.
 * The character itself is prose, and prose belongs in a file you can open,
 * diff and edit outside this box. Saving either one reaches her immediately.
 */
export function PersonalitySection() {
    const [loaded, setLoaded] = useState(() => last(() => api.persona()) ?? null);
    const [draft, setDraft] = useState(() => (loaded ? draftOf(loaded) : null));
    // edited since the last save: the form is drawn before the fresh answer lands on it
    const touched = useRef({});
    const [saving, setSaving] = useState(false);
    const toast = useToast();
    const { refreshPersona } = useBrain();
    const navigate = useNavigate();
    const alive = useRef(true);

    const load = useCallback(async () => {
        try {
            const data = await api.persona();
            if (!alive.current) return;
            setLoaded(data);
            setDraft({ ...draftOf(data), ...touched.current });
        } catch (e) {
            toast.error(t('settingsPersonality.couldNotReadHerPersona'), e.message);
        }
    }, [toast]);

    useEffect(() => {
        alive.current = true;
        load();
        return () => { alive.current = false; };
    }, [load]);

    const dirty = useMemo(() => {
        if (!loaded || !draft) return false;
        return draft.name !== loaded.name
            || draft.pronouns !== loaded.pronouns
            || draft.owner !== loaded.owner
            || draft.soul !== loaded.soul
            || draft.trigger_words !== (loaded.derived_triggers ? '' : loaded.trigger_words.join(', '));
    }, [loaded, draft]);

    const set = (key, value) => {
        touched.current[key] = value;
        setDraft((prev) => ({ ...prev, [key]: value }));
    };

    const save = async () => {
        setSaving(true);
        try {
            await api.savePersona({
                name: draft.name,
                pronouns: draft.pronouns,
                owner: draft.owner,
                soul: draft.soul,
                trigger_words: draft.trigger_words
                    .split(',').map((w) => w.trim()).filter(Boolean),
            });
            touched.current = {};
            await load();
            await refreshPersona();
            toast.success(t('common.saved'), t('settingsPersonality.sheIsAlreadyBeingHerself'));
        } catch (e) {
            toast.error(t('common.nothingWasSaved'), e.message);
        } finally {
            setSaving(false);
        }
    };

    if (!draft) {
        return (
            <div className="space-y-3">
                <Skeleton className="h-32" />
                <Skeleton className="h-72" />
            </div>
        );
    }

    // what the gate will listen for once this is saved: what you chose, plus
    // her own name, which always reaches her
    const chosen = draft.trigger_words.split(',').map((w) => w.trim().toLowerCase()).filter(Boolean);
    const named = draft.name.trim().toLowerCase();
    const listening = [...new Set([...chosen, named, named.split(' ')[0]].filter(Boolean))];

    return (
        <>
            {!loaded?.customised && (
                <Glass quiet className="mb-2.5 flex flex-wrap items-center justify-between gap-3 rounded-b3 p-4 sm:p-5">
                    <div className="min-w-0">
                        <h2 className="font-display text-[13px] font-semibold text-text">
                            {t('settingsPersonality.sheIsStillTheCharacter')}
                        </h2>
                        <p className="mt-1 text-[12px] leading-snug text-faint">
                            {t('settingsPersonality.answerAFewOpenQuestions')}
                        </p>
                    </div>
                    <Button variant="outline" size="sm" onClick={() => navigate('/dashboard/onboarding')}>
                        <Sparkles size={13} /> {t('settingsPersonality.setHerUp')}
                    </Button>
                </Glass>
            )}

            <Group
                title={t('common.name')}
                description={t('settingsPersonality.everythingFollowsThisWhat')}
            >
                <div className="grid gap-3 sm:grid-cols-2">
                    <Field label={t('settingsPersonality.called')} htmlFor="persona-name">
                        <TextInput
                            id="persona-name"
                            value={draft.name}
                            onChange={(e) => set('name', e.target.value)}
                            placeholder="Bea"
                        />
                    </Field>
                    <Field
                        label={t('settingsPersonality.referredToAs')}
                        htmlFor="persona-pronouns"
                        help={t('settingsPersonality.twoOrThreeFormsSeparated')}
                    >
                        <TextInput
                            id="persona-pronouns"
                            list="pronoun-presets"
                            value={draft.pronouns}
                            onChange={(e) => set('pronouns', e.target.value)}
                            placeholder={t('settingsPersonality.sheHer')}
                        />
                        <datalist id="pronoun-presets">
                            {PRONOUN_PRESETS.map((p) => <option key={p} value={p} />)}
                        </datalist>
                    </Field>
                </div>

                <Field
                    label={t('settingsPersonality.whatSheCallsYou')}
                    htmlFor="persona-owner"
                    help={t('settingsPersonality.soSheKnowsWhoIs')}
                >
                    <TextInput
                        id="persona-owner"
                        value={draft.owner}
                        maxLength={60}
                        onChange={(e) => set('owner', e.target.value)}
                        placeholder={t('settingsPersonality.yourNameOrANickname')}
                    />
                </Field>

                <Field
                    label={t('settingsPersonality.alsoAnswersTo')}
                    htmlFor="persona-triggers"
                    help={t('settingsPersonality.extraWordsThatReachHer')}
                >
                    <TextInput
                        id="persona-triggers"
                        value={draft.trigger_words}
                        onChange={(e) => set('trigger_words', e.target.value)}
                        placeholder={listening.join(', ')}
                    />
                </Field>

                <p className="text-[12px] leading-snug text-faint">
                    {t('settingsPersonality.rightNowSheComesRunning')}{' '}
                    {listening.map((word, i) => (
                        <React.Fragment key={word}>
                            {i > 0 && ', '}
                            <span className="font-mono text-dim">{word}</span>
                        </React.Fragment>
                    ))}
                    .
                </p>
            </Group>

            <Group
                title={t('settingsPersonality.character')}
                description={t('settingsPersonality.writtenInHerSecondPerson')}
            >
                <TextArea
                    value={draft.soul}
                    onChange={(e) => set('soul', e.target.value)}
                    rows={22}
                    spellCheck="false"
                    className="font-mono text-[12.5px] leading-relaxed"
                    placeholder="# SOUL — Who {name} Is"
                />
                <RefineBox soul={draft.soul} name={draft.name} onChange={(soul) => set('soul', soul)} />
                {loaded?.customised && (
                    <Button variant="ghost" size="sm" onClick={() => navigate('/dashboard/onboarding')}>
                        <Sparkles size={13} /> {t('settingsPersonality.startANewCharacter')}
                    </Button>
                )}
                <p className="tnum text-[12px] text-faint">
                    <Rich id="settingsPersonality.charactersThePreviousVersion" values={{ count: draft.soul.length }} tags={{ span: (text) => <span className="font-mono">{text}</span> }} />
                </p>
            </Group>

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
                            <Button variant="ghost" size="sm" onClick={load}>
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
