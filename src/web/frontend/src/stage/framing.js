/**
 * How tall a slice of her the camera takes, and where it is centred.
 *
 * The shot is measured by height, so a frame narrower than it is tall crops her
 * sides. Asked for a width, it steps back and keeps the top edge where it was.
 */

export function fitShot({ centre, span, aspect, minWidth = 0 }) {
    const needed = aspect > 0 ? minWidth / aspect : 0;
    if (needed <= span) return { centre, span };
    return { centre: centre + (span - needed) / 2, span: needed };
}
