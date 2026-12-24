import React from 'react';
import { cn } from '../../lib/cn';
import { dayAndTime, duration, relativeTime, timeOfDay } from '../../lib/format';
import { conclusions, summaryOf, titleOf, whyOf } from '../../lib/dreams';
import { Glass } from '../glass/Glass';
import { DreamSteps } from './DreamSteps';
import { MoonPhase } from './MoonPhase';

/** One dream, what she concluded first and how she got there last. */
export function DreamReport({ dream }) {
    const cut = dream.status === 'woken' || dream.status === 'interrupted';
    const running = dream.status === 'running';
    const found = conclusions(dream.steps);
    const herself = found.herself.length + found.profile.length + found.knew.length > 0;
    const aside = herself || found.matters.length > 0 || found.soon.length > 0 || found.morning.length > 0;

    return (
        <article className="grid gap-2.5 pb-2 xl:grid-cols-12">
            <Glass quiet as="header" className="flex items-start gap-4 rounded-b3 p-5 xl:col-span-12">
                <MoonPhase dream={dream} size={52} />
                <div className="min-w-0">
                    <h1 className="font-display text-2xl font-bold leading-tight text-text">{titleOf(dream)}</h1>
                    <p className="mt-1 text-[12px] text-faint">{whenOf(dream)}</p>
                    <p className="mt-3 max-w-[70ch] text-[14px] leading-relaxed text-dim">{summaryOf(dream)}</p>
                </div>
            </Glass>

            {running && (
                <Panel title="What she is doing" className="xl:col-span-12">
                    <DreamSteps steps={dream.steps} live />
                </Panel>
            )}

            {found.carry && (
                <Glass quiet as="section" className="rounded-b3 p-5 xl:col-span-12">
                    <h2 className="text-[12px] text-faint">What she woke up still thinking about</h2>
                    <p className="mt-2 max-w-[48ch] font-display text-xl leading-snug text-text">{found.carry}</p>
                </Glass>
            )}

            {found.people.length > 0 && (
                <Panel title="What she decided about people" className={aside ? 'xl:col-span-7' : 'xl:col-span-12'}>
                    <ul className="divide-y divide-line">
                        {found.people.map((person) => <Person key={person.card || person.name} person={person} />)}
                    </ul>
                </Panel>
            )}

            {aside && (
                <div className={cn('grid content-start gap-2.5', found.people.length > 0 ? 'xl:col-span-5' : 'xl:col-span-12')}>
                    {herself && (
                        <Panel title="What she worked out about herself">
                            <Lines items={[...found.herself, ...found.profile.map((p) => `Her ${p.key} is ${p.value}`)]} />
                            {found.knew.length > 0 && (
                                <p className="mt-2 text-[12px] leading-snug text-faint">
                                    She already knew: {found.knew.join('; ')}
                                </p>
                            )}
                        </Panel>
                    )}
                    {found.matters.length > 0 && (
                        <Panel title="What is open with people">
                            <ul className="space-y-2">
                                {found.matters.map((matter) => (
                                    <li key={`${matter.change}:${matter.what}`} className="text-[13px] leading-snug text-dim">
                                        {matter.what}
                                        <span className="block text-[11px] text-faint">with {matter.name}, {matter.said}</span>
                                    </li>
                                ))}
                            </ul>
                        </Panel>
                    )}
                    {found.soon.length > 0 && (
                        <Panel title="To remember for a few days">
                            <ul className="space-y-2">
                                {found.soon.map((fact) => (
                                    <li key={fact.text} className="text-[13px] leading-snug text-dim">
                                        {fact.text}
                                        <span className="block text-[11px] text-faint">{fades(fact.until)}</span>
                                    </li>
                                ))}
                            </ul>
                        </Panel>
                    )}
                    {found.morning.length > 0 && (
                        <Panel title="On her mind when she woke">
                            <Lines items={found.morning} />
                        </Panel>
                    )}
                </div>
            )}

            {found.sittings.length > 0 && (
                <Panel title="What she went back over" className="xl:col-span-12">
                    <ul className="divide-y divide-line">
                        {found.sittings.map((sitting) => <Sitting key={sitting.id} sitting={sitting} running={running} cut={cut} />)}
                    </ul>
                </Panel>
            )}

            {!running && dream.steps.length > 0 && (
                <Glass quiet className="rounded-b3 p-5 xl:col-span-12">
                    <details>
                        <summary className="cursor-pointer font-display text-[14px] font-semibold text-text">
                            Every step, minute by minute
                        </summary>
                        <DreamSteps steps={dream.steps} className="mt-4" />
                    </details>
                </Glass>
            )}
        </article>
    );
}

function whenOf(dream) {
    const asleep = dream.ended_at ? dream.ended_at - dream.started_at : 0;
    const when = dayAndTime(dream.started_at) + (asleep >= 1 ? `, asleep for ${duration(asleep)}` : '');
    return [when, whyOf(dream)].filter(Boolean).join('. ');
}

const fades = (until) => (until * 1000 < Date.now() ? `Faded ${relativeTime(until)}` : `Until ${dayAndTime(until)}`);

function Panel({ title, className, children }) {
    return (
        <Glass quiet as="section" className={cn('rounded-b3 p-5', className)}>
            <h2 className="mb-3 font-display text-[14px] font-semibold text-text">{title}</h2>
            {children}
        </Glass>
    );
}

function Lines({ items }) {
    return (
        <ul className="space-y-1.5">
            {items.map((item) => <li key={item} className="max-w-[70ch] text-[13px] leading-snug text-dim">{item}</li>)}
        </ul>
    );
}

function Person({ person }) {
    return (
        <li className="py-3 first:pt-0 last:pb-0">
            <p className="flex flex-wrap items-baseline gap-x-2">
                <span className="font-display text-[14px] font-semibold text-text">{person.name}</span>
                {person.newCard && <span className="text-[12px] text-cognition">wrote them down for the first time</span>}
                {!person.card && <span className="text-[12px] text-faint">noted, but not close enough for a card</span>}
            </p>
            {person.learned.length > 0 && <div className="mt-1"><Lines items={person.learned} /></div>}
            {person.attitude && (
                <p className="mt-1 text-[13px] leading-snug text-dim">
                    How she sees them: <span className="text-text">{person.attitude}</span>
                    {person.attitudeWas && <span className="text-faint"> (before: {person.attitudeWas})</span>}
                </p>
            )}
            {person.forgot.length > 0 && (
                <p className="mt-1 text-[12px] leading-snug text-faint">Let go of, to make room: {person.forgot.join('; ')}</p>
            )}
        </li>
    );
}

function Sitting({ sitting, running, cut }) {
    const untitled = running ? 'Reading it now' : cut ? 'Left half read' : 'Untitled';
    const told = sitting.rooms.filter((room) => room.recap);
    return (
        <li className="py-4 first:pt-0 last:pb-0">
            <h3 className="font-display text-[14px] font-semibold text-text">
                {sitting.title || (sitting.trouble ? 'Untitled' : untitled)}
            </h3>
            <p className="text-[12px] text-faint">
                {dayAndTime(sitting.from)} to {timeOfDay(sitting.to)}, {sitting.lines} lines
                {sitting.leftOut > 0 && `. It was too long to read whole: she skipped the first ${sitting.leftOut} entries`}
            </p>
            {sitting.trouble && (
                <p className="mt-2 text-[13px] text-flux-err">
                    She could not make sense of it: {sitting.trouble.why}.{' '}
                    {sitting.trouble.givenUp ? 'She will not try again.' : 'She will try again in her next dream.'}
                </p>
            )}
            {told.map((room) => (
                <p key={room.key} className="mt-2 max-w-[75ch] text-[13px] leading-relaxed text-dim">
                    <span className="text-text">{room.name}.</span> {room.recap}
                </p>
            ))}
            {sitting.strays.map((text) => (
                <p key={text} className="mt-2 max-w-[75ch] text-[13px] leading-relaxed text-dim">{text}</p>
            ))}
            {told.length === 0 && sitting.strays.length === 0 && sitting.rooms.length > 0 && (
                <p className="mt-2 text-[13px] text-dim">{sitting.rooms.map((room) => room.name).join(', ')}</p>
            )}
            {sitting.page && (
                <details className="mt-3">
                    <summary className="cursor-pointer text-[13px] text-dim hover:text-text">Read her diary page</summary>
                    <p className="mt-2 max-w-[70ch] whitespace-pre-wrap border-l border-line-strong pl-4 text-[13px] leading-relaxed text-dim">
                        {sitting.page}
                    </p>
                </details>
            )}
        </li>
    );
}
