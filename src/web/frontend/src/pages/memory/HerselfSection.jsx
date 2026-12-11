import React, { useCallback, useEffect, useState } from 'react';
import { Flame, IdCard, Sparkles } from 'lucide-react';
import { api } from '../../api';
import { relativeTime, titleCase } from '../../lib/format';
import { useToast } from '../../state/ToastProvider';
import { Button } from '../../components/ui/controls';
import { Badge } from '../../components/ui/feedback';
import { Select, TextInput } from '../../components/ui/fields';
import { fromNow } from '../../lib/memory';
import { AddRow, EditableRow, Panel, SectionSkeleton } from './parts';

const LIFETIMES = [
    { hours: 1, label: '1 hour' },
    { hours: 6, label: '6 hours' },
    { hours: 24, label: '1 day' },
    { hours: 72, label: '3 days' },
    { hours: 168, label: '1 week' },
];

export default function HerselfSection({ onChanged }) {
    const [self, setSelf] = useState(null);
    const [hours, setHours] = useState(6);
    const toast = useToast();

    const load = useCallback(() => api.selfLore().then(setSelf).catch((e) => {
        setSelf({ facts: [], profile: {}, hot_facts: [] });
        toast.error('Could not read what she knows about herself', e.message);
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
                title="What she has worked out about herself"
                hint="Written by the dream pass. Her soul file never moves; this grows. The latest 15 go into every prompt."
                count={self.facts.length}
                bodyClassName="space-y-1"
            >
                {self.facts.length === 0 && (
                    <p className="py-4 text-center text-[12px] text-faint">Nothing yet: a dream only keeps what is new and concrete about her.</p>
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
                                {index < self.facts.length - 15 && <span>not in the prompt</span>}
                            </>
                        )}
                    />
                ))}
                <AddRow className="pt-2" placeholder="Something true about her" onAdd={(text) => apply(api.addSelfFact(text))} />
            </Panel>

            <div className="space-y-2.5">
                <Panel
                    icon={Flame}
                    tone="var(--vital)"
                    title="True right now"
                    hint="Short-lived facts that fade on their own. Always in her head while they last."
                    count={self.hot_facts.length}
                    bodyClassName="space-y-1"
                >
                    {self.hot_facts.length === 0 && (
                        <p className="py-3 text-center text-[12px] text-faint">Nothing volatile in her head at the moment.</p>
                    )}
                    {self.hot_facts.map((fact) => (
                        <EditableRow
                            key={fact.id}
                            text={fact.text}
                            onDelete={() => apply(api.deleteHotFact(fact.id))}
                            meta={(
                                <>
                                    <Badge>{fact.source === 'owner' ? 'you' : fact.source.replace('_', ' ')}</Badge>
                                    <span>fades {fromNow(fact.expires_at)}</span>
                                </>
                            )}
                        />
                    ))}
                    <AddRow
                        className="pt-2"
                        placeholder="e.g. today is the server's anniversary"
                        onAdd={(text) => apply(api.addHotFact(text, hours))}
                        extra={(
                            <div className="w-24 shrink-0">
                                <Select value={hours} onChange={(e) => setHours(Number(e.target.value))} className="h-8 py-0! text-[12px]" aria-label="How long it stays true">
                                    {LIFETIMES.map((l) => <option key={l.hours} value={l.hours}>{l.label}</option>)}
                                </Select>
                            </div>
                        )}
                    />
                </Panel>

                <Panel icon={IdCard} title="Her profile" hint="The few structured bits the morning pass reads, like her birthday." count={profile.length} bodyClassName="space-y-1">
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
            toast.error('Could not add it', err.message);
        }
    };
    return (
        <form onSubmit={submit} className="flex gap-1.5 pt-2">
            <div className="w-28 shrink-0">
                <TextInput value={key} onChange={(e) => setKey(e.target.value)} placeholder="name" className="h-8 py-0! text-[12px]" />
            </div>
            <div className="min-w-0 flex-1">
                <TextInput value={value} onChange={(e) => setValue(e.target.value)} placeholder="value" className="h-8 py-0! text-[12px]" />
            </div>
            <Button size="sm" variant="outline" type="submit" disabled={!key.trim() || !value.trim()}>Add</Button>
        </form>
    );
}
