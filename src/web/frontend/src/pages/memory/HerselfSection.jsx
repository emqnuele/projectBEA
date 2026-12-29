import React, { useCallback, useEffect, useState } from 'react';
import { Flame, IdCard, Sparkles } from 'lucide-react';
import { api, last } from '../../api';
import { relativeTime, titleCase } from '../../lib/format';
import { useToast } from '../../state/ToastProvider';
import { Button } from '../../components/ui/controls';
import { Badge } from '../../components/ui/feedback';
import { Select, TextInput } from '../../components/ui/fields';
import { fromNow } from '../../lib/memory';
import { AddRow, EditableRow, Panel, SectionSkeleton } from './parts';
import { t } from '../../i18n/index.js';

const LIFETIMES = [
    { hours: 1, get label() { return t('memoryHerself.n1Hour'); } },
    { hours: 6, get label() { return t('memoryHerself.n6Hours'); } },
    { hours: 24, get label() { return t('memoryHerself.n1Day'); } },
    { hours: 72, get label() { return t('memoryHerself.n3Days'); } },
    { hours: 168, get label() { return t('memoryHerself.n1Week'); } },
];

export default function HerselfSection({ onChanged }) {
    const [self, setSelf] = useState(() => last(() => api.selfLore()) ?? null);
    const [hours, setHours] = useState(6);
    const toast = useToast();

    const load = useCallback(() => api.selfLore().then(setSelf).catch((e) => {
        setSelf((was) => was ?? { facts: [], profile: {}, hot_facts: [] });
        toast.error(t('memoryHerself.couldNotReadWhatShe'), e.message);
    }), [toast]);

    useEffect(() => { load(); }, [load]);

    // every write answers with the whole snapshot, so the screen never drifts
    const apply = (promise) => promise.then((next) => { setSelf(next); onChanged?.(); });

    if (self === null) return <SectionSkeleton />;

    const profile = Object.entries(self.profile || {});

    return (
        <div className="mx-auto grid w-full max-w-5xl gap-2.5 lg:grid-cols-[1.3fr_1fr]">
            <Panel
                icon={Sparkles}
                tone="var(--cognition)"
                title={t('memoryHerself.whatSheHasWorkedOut')}
                hint={t('memoryHerself.writtenByTheDreamPass')}
                count={self.facts.length}
                bodyClassName="space-y-1"
            >
                {self.facts.length === 0 && (
                    <p className="py-4 text-center text-[12px] text-faint">{t('memoryHerself.nothingYetADreamOnly')}</p>
                )}
                {self.facts.map((fact, index) => (
                    <EditableRow
                        key={fact.id}
                        text={fact.text}
                        onSave={(text) => apply(api.editSelfFact(fact.id, text))}
                        onDelete={() => apply(api.deleteSelfFact(fact.id))}
                        meta={(
                            <>
                                <span className="tnum">#{String(index + 1).padStart(2, '0')}</span>
                                <span>{relativeTime(fact.created_at)}</span>
                                {index < self.facts.length - 15 && <span>{t('memoryHerself.notInThePrompt')}</span>}
                            </>
                        )}
                    />
                ))}
                <AddRow className="pt-2" placeholder={t('memoryHerself.somethingTrueAboutHer')} onAdd={(text) => apply(api.addSelfFact(text))} />
            </Panel>

            <div className="space-y-2.5">
                <Panel
                    icon={Flame}
                    tone="var(--vital)"
                    title={t('memoryHerself.trueRightNow')}
                    hint={t('memoryHerself.shortLivedFactsThatFade')}
                    count={self.hot_facts.length}
                    bodyClassName="space-y-1"
                >
                    {self.hot_facts.length === 0 && (
                        <p className="py-3 text-center text-[12px] text-faint">{t('memoryHerself.nothingVolatileInHerHead')}</p>
                    )}
                    {self.hot_facts.map((fact) => (
                        <EditableRow
                            key={fact.id}
                            text={fact.text}
                            onDelete={() => apply(api.deleteHotFact(fact.id))}
                            meta={(
                                <>
                                    <Badge>{fact.source === 'owner' ? t('memoryHerself.you') : fact.source.replace('_', ' ')}</Badge>
                                    <span>{t('memoryHerself.fades', { expires_at: fromNow(fact.expires_at) })}</span>
                                </>
                            )}
                        />
                    ))}
                    <AddRow
                        className="pt-2"
                        placeholder={t('memoryHerself.eGTodayIsThe')}
                        onAdd={(text) => apply(api.addHotFact(text, hours))}
                        extra={(
                            <div className="w-24 shrink-0">
                                <Select value={hours} onChange={(e) => setHours(Number(e.target.value))} className="h-8 py-0! text-[12px]" aria-label={t('memoryHerself.howLongItStaysTrue')}>
                                    {LIFETIMES.map((l) => <option key={l.hours} value={l.hours}>{l.label}</option>)}
                                </Select>
                            </div>
                        )}
                    />
                </Panel>

                <Panel icon={IdCard} title={t('memoryHerself.herProfile')} hint={t('memoryHerself.theFewStructuredBitsThe')} count={profile.length} bodyClassName="space-y-1">
                    {profile.map(([key, value]) => (
                        <EditableRow
                            key={key}
                            text={String(value)}
                            onSave={(text) => apply(api.setProfile(key, text))}
                            onDelete={() => apply(api.deleteProfile(key))}
                        >
                            <p className="flex gap-3 text-[12.5px]">
                                <span className="w-24 shrink-0 text-faint">{titleCase(key)}</span>
                                <span className="min-w-0 flex-1 text-text">{String(value)}</span>
                            </p>
                        </EditableRow>
                    ))}
                    <ProfileAdd onAdd={(key, value) => apply(api.setProfile(key, value))} />
                </Panel>
            </div>
        </div>
    );
}

function ProfileAdd({ onAdd }) {
    const [key, setKey] = useState('');
    const [value, setValue] = useState('');
    const toast = useToast();
    const submit = async (e) => {
        e.preventDefault();
        try {
            await onAdd(key.trim().toLowerCase().replace(/\s+/g, '_'), value.trim());
            setKey('');
            setValue('');
        } catch (err) {
            toast.error(t('common.couldNotAddIt'), err.message);
        }
    };
    return (
        <form onSubmit={submit} className="flex gap-1.5 pt-2">
            <div className="w-28 shrink-0">
                <TextInput value={key} onChange={(e) => setKey(e.target.value)} placeholder={t('memoryHerself.name')} className="h-8 py-0! text-[12px]" />
            </div>
            <div className="min-w-0 flex-1">
                <TextInput value={value} onChange={(e) => setValue(e.target.value)} placeholder={t('memoryHerself.value')} className="h-8 py-0! text-[12px]" />
            </div>
            <Button size="sm" variant="outline" type="submit" disabled={!key.trim() || !value.trim()}>{t('common.add')}</Button>
        </form>
    );
}
