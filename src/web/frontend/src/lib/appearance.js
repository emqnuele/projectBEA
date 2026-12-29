/** What Settings › Appearance offers, and how a saved choice is read back. */

export const DEFAULTS = {
    theme: 'dark',          // dark | light
    accent: '#3d7dff',      // the one hue the interface is allowed
    glass: true,            // refraction on or off entirely
    frost: 18,              // blur behind the surface, px
    light: 0.5,             // specular highlight strength
    depth: 1,               // how far the surface floats off the page
    splay: 0.62,            // how far in from the rim the warp reaches
    refraction: 42,         // displacement scale — the water-droplet bend
    dispersion: 26,         // RGB split at the edge, the rainbow fringe
    saturate: 1.5,          // colour lift of whatever is behind
    backdrop: true,         // the silk behind everything
};

/** The settings a browser saved, over the defaults; anything unreadable is the defaults. */
export function readAppearance(text) {
    let saved;
    try {
        saved = JSON.parse(text || '{}');
    } catch {
        return { ...DEFAULTS };
    }
    const { dither, ...rest } = saved || {};
    // the backdrop used to be a dithered field: whoever turned that off wants none
    return { ...DEFAULTS, ...(typeof dither === 'boolean' && { backdrop: dither }), ...rest };
}
