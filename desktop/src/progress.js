/** What to show of a download, from what tools/bootstrap.py says of it. */

const NAMED = 2;
const size = (mb) => `${Math.max(1, Math.round(mb))} MB`;

/**
 * `waiting` is [[name, megabytes]] of what is still coming down, `done` and
 * `total` are megabytes. The biggest are named: they are what is being waited for.
 */
export function downloading({ waiting, done, total }, t) {
    if (!(total > 0) || !Array.isArray(waiting)) return { detail: '', progress: null };
    if (!waiting.length) return { detail: t.placing, progress: 1 };
    const biggest = [...waiting].sort((a, b) => b[1] - a[1]);
    const names = biggest.slice(0, NAMED).map(([name, mb]) => `${name} (${size(mb)})`).join(', ');
    const others = biggest.length - NAMED;
    return {
        detail: `${Math.round(done)} / ${size(total)}  ·  ${t.missing} ${names}${others > 0 ? ` +${others}` : ''}`,
        progress: Math.min(done / total, 1),
    };
}
