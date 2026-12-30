import { fromLocalInput, toLocalInput } from './memory.js';
import { dayAndTime, timeOfDay } from './format.js';
import { locale } from '../i18n/index.js';

/**
 * Something with a day, between how the engine keeps it (seconds, an all day
 * one ending at the midnight after) and how a form asks for it (a day, maybe
 * an hour, maybe a last day).
 */

const DAY = 86400;
export const BLANK = { what: '', day: '', time: '', until: '', place: '', who: '', yearly: false };

const dayOf = (seconds) => toLocalInput(seconds).slice(0, 10);

export function toForm(event) {
    if (!event) return BLANK;
    // the last day is the one before the midnight it ends at
    const until = event.all_day && event.starts_at ? dayOf(event.ends_at - 1) : '';
    const day = event.starts_at ? dayOf(event.starts_at) : '';
    return {
        what: event.what,
        day,
        time: event.starts_at && !event.all_day ? toLocalInput(event.starts_at).slice(11) : '',
        until: until === day ? '' : until,
        place: event.place || '',
        who: event.people.join(', '),
        yearly: Boolean(event.every_year),
    };
}

/** What to send for a filled form. `was` is the event being corrected, if it is one. */
export function fromForm(form, was = null) {
    const allDay = !form.time;
    const start = form.day ? fromLocalInput(`${form.day}T${form.time || '00:00'}`) : 0;
    let end = 0;
    if (start && allDay && form.until > form.day) {
        const last = new Date(`${form.until}T00:00`);
        // the calendar's next day, not 24 hours on: the clocks change
        last.setDate(last.getDate() + 1);
        end = last.getTime() / 1000;
    } else if (start && !allDay && was?.starts_at && !was.all_day) {
        end = start + (was.ends_at - was.starts_at);
    }
    return {
        what: form.what.trim(),
        starts_at: start || 0,
        ends_at: end,
        all_day: Boolean(start) && allDay,
        // "in spring" is all there is to go by until it gets a day
        when_text: start ? '' : was?.when_text || '',
        place: form.place.trim(),
        people: form.who.split(',').map((name) => name.trim()).filter(Boolean),
        every_year: Boolean(start) && form.yearly,
        status: was?.status || '',
        outcome: was?.outcome || '',
    };
}

/** The same event with something about how it went. */
export const closed = (event, status, outcome = '') => ({ ...fromForm(toForm(event), event), ends_at: event.ends_at, status, outcome });

/** When it is, as a calendar says it; '' for one with no day. */
export function whenText(event, now = Date.now() / 1000) {
    if (!event.starts_at) return event.when_text || '';
    const day = (seconds) => {
        const date = new Date(seconds * 1000);
        const sameYear = date.getFullYear() === new Date(now * 1000).getFullYear();
        return date.toLocaleDateString(locale(), {
            weekday: 'short', day: 'numeric', month: 'short', ...(sameYear ? {} : { year: 'numeric' }),
        });
    };
    if (!event.all_day) return `${day(event.starts_at)}, ${timeOfDay(event.starts_at)}`;
    const last = event.ends_at - 1;
    return last - event.starts_at < DAY + 3600 && dayOf(last) === dayOf(event.starts_at)
        ? day(event.starts_at)
        : `${day(event.starts_at)} – ${day(last)}`;
}

export const eventsOf = (events, personId) => (personId
    ? Object.fromEntries(Object.entries(events).map(([key, list]) => [key, list.filter((e) => e.person_ids.includes(personId))]))
    : events);

/** The line a dream's event is told with. */
export const dreamtWhen = (event) => (event.starts_at ? (event.all_day ? whenText({ ...event, ends_at: event.starts_at + 1 }) : dayAndTime(event.starts_at)) : '');
