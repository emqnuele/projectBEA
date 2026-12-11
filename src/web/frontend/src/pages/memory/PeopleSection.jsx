import React, { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { motion } from 'framer-motion';
import { ArrowRight, Heart, Search, Thermometer, User } from 'lucide-react';
import { api } from '../../api';
import { relativeTime } from '../../lib/format';
import {
    initials, matchesPerson, PEOPLE_SORTS, platformLabel, platformsOf, sortPeople,
} from '../../lib/memory';
import { useToast } from '../../state/ToastProvider';
import { Glass } from '../../components/glass/Glass';
import { Badge, EmptyState } from '../../components/ui/feedback';
import { Chips, SearchBox, SectionSkeleton } from './parts';

export default function PeopleSection() {
    const [people, setPeople] = useState(null);
    const [query, setQuery] = useState('');
    const [sort, setSort] = useState('recent');
    const toast = useToast();

    useEffect(() => {
        api.people().then(setPeople).catch((e) => {
            setPeople([]);
            toast.error('Could not read her cards', e.message);
        });
    }, [toast]);

    const shown = useMemo(
        () => (people ? sortPeople(people.filter((p) => matchesPerson(p, query)), sort) : []),
        [people, query, sort],
    );

    if (people === null) return <SectionSkeleton />;

    if (people.length === 0) {
        return (
            <EmptyState icon={User} title="She has not written anyone down yet">
                A card appears once someone has been around long enough to be worth remembering:
                a regular, a donor, someone she talked to one on one. The dream pass writes them.
            </EmptyState>
        );
    }

    return (
        <div className="space-y-2.5">
            <div className="flex flex-wrap items-center gap-2">
                <SearchBox
                    value={query}
                    onChange={setQuery}
                    icon={Search}
                    placeholder="Find by any name, account or fact"
                    className="w-full sm:w-80"
                />
                <Chips
                    value={sort}
                    onChange={setSort}
                    options={Object.entries(PEOPLE_SORTS).map(([value, s]) => ({ value, label: s.label }))}
                />
                <span className="ml-auto font-mono text-[10px] text-faint">{shown.length} of {people.length}</span>
            </div>

            {shown.length === 0 ? (
                <EmptyState icon={Search} title="Nobody matches">Try another name: every alias and account on a card is searched.</EmptyState>
            ) : (
                <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
                    {shown.map((person, index) => (
                        <motion.div
                            key={person.person_id}
                            initial={{ opacity: 0, y: 8 }}
                            animate={{ opacity: 1, y: 0 }}
                            transition={{ delay: Math.min(index * 0.025, 0.25) }}
                        >
                            <PersonTile person={person} />
                        </motion.div>
                    ))}
                </div>
            )}
        </div>
    );
}

function PersonTile({ person }) {
    const aliases = (person.names || []).filter((n) => n && n !== person.name);
    const platforms = platformsOf(person.identities);

    return (
        <Link to={`/dashboard/memory/people/${encodeURIComponent(person.person_id)}`} className="group block h-full">
            <Glass quiet className="flex h-full flex-col rounded-b3 p-4 transition-colors group-hover:border-line-strong">
                <div className="flex items-start gap-3">
                    <span
                        className="grid h-10 w-10 shrink-0 place-items-center rounded-b2 font-display text-[13px] font-bold"
                        style={{ background: 'var(--cognition-soft)', color: 'var(--cognition)' }}
                    >
                        {initials(person.name)}
                    </span>
                    <div className="min-w-0 flex-1">
                        <p className="truncate font-display text-[14px] font-semibold text-text">{person.name}</p>
                        {aliases.length > 0 && (
                            <p className="truncate text-[11px] text-dim" title={aliases.join(', ')}>
                                also {aliases.join(', ')}
                            </p>
                        )}
                        <div className="mt-1.5 flex flex-wrap gap-1">
                            {platforms.map((p) => <Badge key={p}>{platformLabel(p)}</Badge>)}
                            {platforms.length === 0 && <Badge>no account</Badge>}
                        </div>
                    </div>
                    <ArrowRight size={14} className="mt-1 shrink-0 text-faint transition-transform group-hover:translate-x-0.5 group-hover:text-text" />
                </div>

                {person.attitude && (
                    <p className="mt-3 flex items-start gap-2 rounded-b2 px-2.5 py-2 text-[12px] italic leading-snug text-text" style={{ background: 'var(--vital-soft)' }}>
                        <Heart size={12} className="mt-0.5 shrink-0" style={{ color: 'var(--vital)' }} />
                        <span className="line-clamp-3">{person.attitude}</span>
                    </p>
                )}

                {person.facts.length > 0 && (
                    <ul className="mt-3 space-y-1.5">
                        {person.facts.slice(-3).reverse().map((fact, i) => (
                            <li key={i} className="flex gap-2 text-[12px] leading-snug text-dim">
                                <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-[color:var(--text-faint)]" />
                                <span className="line-clamp-2">{fact}</span>
                            </li>
                        ))}
                    </ul>
                )}

                <div className="mt-auto space-y-2 pt-3">
                    {person.mood && (
                        <p className="flex items-center gap-1.5 text-[11px] italic text-dim">
                            <Thermometer size={11} className="shrink-0 text-faint" /> {person.mood}
                        </p>
                    )}
                    <p className="flex justify-between font-mono text-[10px] text-faint">
                        <span>{person.facts.length} {person.facts.length === 1 ? 'fact' : 'facts'} · {person.identities.length} {person.identities.length === 1 ? 'account' : 'accounts'}</span>
                        <span>{relativeTime(person.last_updated)}</span>
                    </p>
                </div>
            </Glass>
        </Link>
    );
}
