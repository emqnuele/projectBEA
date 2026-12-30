import React from 'react';
import { Link } from 'react-router-dom';
import { cn } from '../../lib/cn';
import { dayAndTime, duration, relativeTime, timeOfDay } from '../../lib/format';
import { dreamtWhen } from '../../lib/events';
import { conclusions, summaryOf, titleOf, whyOf } from '../../lib/dreams';
import { Glass } from '../glass/Glass';
import { DreamSteps } from './DreamSteps';
import { MoonPhase } from './MoonPhase';
import { t } from '../../i18n/index.js';
import { Rich } from '../../i18n/Rich';

/** One dream, what she concluded first and how she got there last. */
export function DreamReport({ dream }) {
    const cut = dream.status === 'woken' || dream.status === 'interrupted';
    const running = dream.status === 'running';
    const found = conclusions(dream.steps);
    const herself = found.herself.length + found.profile.length + found.knew.length > 0;
    const aside = herself || found.matters.length > 0 || found.events.length > 0 || found.soon.length > 0 || found.morning.length > 0;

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
                <Panel title={t('dreamReport.whatSheIsDoing')} className="xl:col-span-12">
                    <DreamSteps steps={dream.steps} live />
                </Panel>
            )}

            {found.carry && (
                <Glass quiet as="section" className="rounded-b3 p-5 xl:col-span-12">
                    <h2 className="text-[12px] text-faint">{t('dreamReport.whatSheWokeUpStill')}</h2>
                    <p className="mt-2 max-w-[48ch] font-display text-xl leading-snug text-text">{found.carry}</p>
                </Glass>
            )}

            {found.people.length > 0 && (
                <Panel title={t('dreamReport.whatSheDecidedAboutPeople')} className={aside ? 'xl:col-span-7' : 'xl:col-span-12'}>
                    <ul className="divide-y divide-line">
                        {found.people.map((person) => <Person key={person.card || person.name} person={person} />)}
                    </ul>
                </Panel>
            )}

            {aside && (
                <div className={cn('grid content-start gap-2.5', found.people.length > 0 ? 'xl:col-span-5' : 'xl:col-span-12')}>
                    {herself && (
                        <Panel title={t('dreamReport.whatSheWorkedOutAbout')}>
                            <Lines items={[...found.herself, ...found.profile.map((p) => t('dreamReport.herIs', { key: p.key, value: p.value }))]} />
                            {found.knew.length > 0 && (
                                <p className="mt-2 text-[12px] leading-snug text-faint">
                                    {t('dreamReport.sheAlreadyKnew', { value: found.knew.join('; ') })}
                                </p>
                            )}
                        </Panel>
                    )}
                    {found.matters.length > 0 && (
                        <Panel title={t('dreamReport.whatIsOpenWithPeople')}>
                            <ul className="space-y-2">
                                {found.matters.map((matter) => (
                                    <li key={`${matter.change}:${matter.what}`} className="text-[13px] leading-snug text-dim">
                                        {matter.what}
                                        <span className="block text-[12px] text-faint">{t('dreamReport.with', { name: matter.name, said: matter.said })}</span>
                                    </li>
                                ))}
                            </ul>
                        </Panel>
                    )}
                    {found.events.length > 0 && (
                        <Panel title={t('dreamReport.whatHasADay')}>
                            <ul className="space-y-2">
                                {found.events.map((event) => (
                                    <li key={event.event} className="text-[13px] leading-snug text-dim">
                                        {event.what}{event.outcome && `: ${event.outcome}`}
                                        <span className="block text-[12px] text-faint">
                                            {[event.said, dreamtWhen(event), event.who.join(', ')].filter(Boolean).join(', ')}
                                        </span>
                                    </li>
                                ))}
                            </ul>
                        </Panel>
                    )}
                    {found.soon.length > 0 && (
                        <Panel title={t('dreamReport.toRememberForAFew')}>
                            <ul className="space-y-2">
                                {found.soon.map((fact) => (
                                    <li key={fact.text} className="text-[13px] leading-snug text-dim">
                                        {fact.text}
                                        <span className="block text-[12px] text-faint">{fades(fact.until)}</span>
                                    </li>
                                ))}
                            </ul>
                        </Panel>
                    )}
                    {found.morning.length > 0 && (
                        <Panel title={t('dreamReport.onHerMindWhenShe')}>
                            <Lines items={found.morning} />
                        </Panel>
                    )}
                </div>
            )}

            {found.sittings.length > 0 && (
                <Panel title={t('dreamReport.whatSheWentBackOver')} className="xl:col-span-12">
                    <ul className="divide-y divide-line">
                        {found.sittings.map((sitting) => <Sitting key={sitting.id} sitting={sitting} running={running} cut={cut} />)}
                    </ul>
                </Panel>
            )}

            {!running && dream.steps.length > 0 && (
                <Glass quiet className="rounded-b3 p-5 xl:col-span-12">
                    <details>
                        <summary className="cursor-pointer font-display text-[14px] font-semibold text-text">
                            {t('dreamReport.everyStepMinuteByMinute')}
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
    const when = dayAndTime(dream.started_at) + (asleep >= 1 ? `, ${t('dreamReport.asleepFor', { asleep: duration(asleep) })}` : '');
    return [when, whyOf(dream)].filter(Boolean).join('. ');
}

const fades = (until) => (until * 1000 < Date.now() ? t('dreamReport.faded', { until: relativeTime(until) }) : t('dreamReport.until', { until: dayAndTime(until) }));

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
                {person.newCard && <span className="text-[12px] text-cognition">{t('dreamReport.wroteThemDownForThe')}</span>}
                {!person.card && <span className="text-[12px] text-faint">{t('dreamReport.notedButNotCloseEnough')}</span>}
            </p>
            {person.learned.length > 0 && <div className="mt-1"><Lines items={person.learned} /></div>}
            {person.attitude && (
                <p className="mt-1 text-[13px] leading-snug text-dim">
                    <Rich id="dreamReport.howSheSeesThem" values={{ attitude: person.attitude }} tags={{ span: (text) => <span className="text-text">{text}</span> }} />
                    {person.attitudeWas && <span className="text-faint"> {t('dreamReport.before', { attitudeWas: person.attitudeWas })}</span>}
                </p>
            )}
            {person.forgot.length > 0 && (
                <p className="mt-1 text-[12px] leading-snug text-faint">{t('dreamReport.letGoOfToMake', { value: person.forgot.join('; ') })}</p>
            )}
        </li>
    );
}

function Sitting({ sitting, running, cut }) {
    const untitled = running ? t('dreamReport.readingItNow') : cut ? t('dreamReport.leftHalfRead') : t('dreamReport.untitled');
    const told = sitting.rooms.filter((room) => room.recap);
    return (
        <li className="py-4 first:pt-0 last:pb-0">
            <h3 className="font-display text-[14px] font-semibold text-text">
                {sitting.title || (sitting.trouble ? t('dreamReport.untitled') : untitled)}
            </h3>
            <p className="text-[12px] text-faint">
                {t('dreamReport.toLines', { from: dayAndTime(sitting.from), to: timeOfDay(sitting.to), lines: sitting.lines })}
                {sitting.leftOut > 0 && `. ${t('dreamReport.itWasTooLongTo', { count: sitting.leftOut })}`}
            </p>
            {sitting.trouble && (
                <p className="mt-2 text-[13px] text-flux-err">
                    {t('dreamReport.sheCouldNotMakeSense', { why: sitting.trouble.why })}{' '}
                    {sitting.trouble.givenUp ? t('dreamReport.sheWillNotTryAgain') : t('dreamReport.sheWillTryAgainIn')}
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
            <p className="mt-2 text-[13px]">
                <Link to={`/dashboard/days/${sitting.id}`} className="text-dim underline underline-offset-2 hover:text-text">
                    {t('dreamReport.readTheWholeDay')}
                </Link>
            </p>
            {sitting.page && (
                <details className="mt-3">
                    <summary className="cursor-pointer text-[13px] text-dim hover:text-text">{t('dreamReport.readHerDiaryPage')}</summary>
                    <p className="mt-2 max-w-[70ch] whitespace-pre-wrap border-l border-line-strong pl-4 text-[13px] leading-relaxed text-dim">
                        {sitting.page}
                    </p>
                </details>
            )}
        </li>
    );
}
