/**
 * The lens behind every refracting glass surface.
 *
 * A real pane of liquid glass is flat in the middle and curls down at the rim,
 * like the edge of a drop of water. Light passing through the curl bends toward
 * the centre, so the rim shows what is just inside it, squeezed. That is the
 * whole effect: nothing moves in the middle, and nothing ever comes from outside
 * the pane.
 *
 * This builds that bend as a displacement map for feDisplacementMap, sized to
 * one element's rounded rectangle:
 *   R = 128 + x * 127, G = 128 + y * 127, 128 meaning "no bend".
 * The vector always points inward along the normal of the rounded rectangle, so
 * the filter only ever samples pixels inside the pane, which is what keeps the
 * edge free of the smears and rainbow tears a noise texture leaves behind.
 */

/** How strongly the rim bends at `t`, 0 at the outer edge and 1 where the pane goes flat. */
export function bend(t) {
    if (t <= 0) return 1;
    if (t >= 1) return 0;
    // the slope of a convex squircle rim, flattened into 0..1: steep at the
    // edge, and gone smoothly (no crease) where the pane turns flat
    const u = 1 - t;
    return u * u * Math.sqrt(u);
}

/**
 * Where a point sits relative to the rounded rectangle's rim.
 * Returns the distance in from the edge and the inward unit normal there.
 */
export function rim(x, y, width, height, radius) {
    const px = x - width / 2;
    const py = y - height / 2;
    const hx = width / 2 - radius;
    const hy = height / 2 - radius;
    const qx = Math.abs(px) - hx;
    const qy = Math.abs(py) - hy;
    const sx = px < 0 ? -1 : 1;
    const sy = py < 0 ? -1 : 1;

    if (qx > 0 && qy > 0) {
        const length = Math.hypot(qx, qy) || 1;
        return { depth: radius - length, nx: (-sx * qx) / length, ny: (-sy * qy) / length };
    }
    if (qx > qy) return { depth: radius - qx, nx: -sx, ny: 0 };
    return { depth: radius - qy, nx: 0, ny: -sy };
}

/**
 * The raw RGBA field for a `width` x `height` map of a pane with this corner
 * radius and rim width. Pure, so it can be tested without a canvas.
 */
export function lensField(width, height, radius, bezel) {
    const w = Math.max(1, Math.round(width));
    const h = Math.max(1, Math.round(height));
    const r = Math.max(0, Math.min(radius, w / 2, h / 2));
    const b = Math.max(1, Math.min(bezel, w / 2, h / 2));
    const data = new Uint8ClampedArray(w * h * 4);

    for (let y = 0; y < h; y++) {
        for (let x = 0; x < w; x++) {
            const i = (y * w + x) * 4;
            const { depth, nx, ny } = rim(x + 0.5, y + 0.5, w, h, r);
            // outside the rounded corner the pane is clipped anyway: leave it still
            const m = depth < 0 ? 0 : bend(depth / b);
            data[i] = 128 + Math.round(nx * m * 127);
            data[i + 1] = 128 + Math.round(ny * m * 127);
            data[i + 2] = 128;
            data[i + 3] = 255;
        }
    }
    return { data, width: w, height: h };
}

// a map is only as sharp as the rim needs: the filter stretches it back up
const MAX_SIDE = 420;
const MIN_RIM_PIXELS = 8;
const cache = new Map();

/** A data URL of the map for one pane, cached by its shape. */
export function lensMap(width, height, radius, bezel) {
    const key = `${Math.round(width)}x${Math.round(height)}:${Math.round(radius)}:${Math.round(bezel)}`;
    const hit = cache.get(key);
    if (hit) {
        cache.delete(key);
        cache.set(key, hit);
        return hit;
    }
    if (typeof document === 'undefined') return null;

    let scale = Math.min(1, MAX_SIDE / Math.max(width, height));
    scale = Math.max(scale, Math.min(1, MIN_RIM_PIXELS / Math.max(bezel, 1)));

    const field = lensField(width * scale, height * scale, radius * scale, bezel * scale);
    const canvas = document.createElement('canvas');
    canvas.width = field.width;
    canvas.height = field.height;
    const context = canvas.getContext('2d');
    if (!context) return null;
    context.putImageData(new ImageData(field.data, field.width, field.height), 0, 0);
    const url = canvas.toDataURL('image/png');

    cache.set(key, url);
    if (cache.size > 48) cache.delete(cache.keys().next().value);
    return url;
}

/**
 * Only Chromium runs an SVG filter inside backdrop-filter. Safari parses
 * `url()` there and then draws nothing, so asking CSS.supports would lie: the
 * engine has to be named. Everywhere else the pane is plain frost, which is
 * still a working surface.
 */
export function canRefract() {
    if (typeof window === 'undefined' || typeof navigator === 'undefined') return false;
    const brands = navigator.userAgentData?.brands;
    if (brands?.length) return brands.some((entry) => /Chromium|Google Chrome|Microsoft Edge/i.test(entry.brand));
    const ua = navigator.userAgent || '';
    return /Chrome\/|Chromium\/|Edg\//.test(ua) && !/Firefox\//.test(ua);
}
