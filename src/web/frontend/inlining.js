/**
 * What the build may fold into another file as a `data:` address.
 *
 * Never a font: the content security policy loads those from her own origin only.
 */
export function inlinable(file) {
    // undefined leaves vite's own size limit in charge
    return /\.(woff2?|ttf|otf)$/i.test(file) ? false : undefined;
}
