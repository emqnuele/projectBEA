import { locale, t } from '../i18n/index.js';

const midnight = (date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();

/** "Today", "Yesterday" or the date, in the reader's own timezone. */
export function dayLabel(value, now = new Date()) {
    const date = new Date(typeof value === 'number' ? value * 1000 : value);
    if (value === '' || value === null || value === undefined || Number.isNaN(date.getTime())) return '';
    // rounded: a day with a clock change in it is not 24 hours long
    const ago = Math.round((midnight(now) - midnight(date)) / 86_400_000);
    if (ago === 0) return t('common.today');
    if (ago === 1) return t('days.yesterday');
    return date.toLocaleDateString(locale(), {
        weekday: 'short', day: 'numeric', month: 'short',
        ...(date.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }),
    });
}

/** The name one of her days goes by: the one she gave it, or when it was. */
export function titleOfDay(day) {
    return day.title?.trim() || (day.active ? t('days.theDaySoFar') : dayLabel(day.started_at));
}
