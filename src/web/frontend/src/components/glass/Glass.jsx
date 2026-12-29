import React, { forwardRef, useCallback, useId, useLayoutEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { cn } from '../../lib/cn';
import { lensMap } from '../../lib/lens';
import { DEFAULTS } from '../../lib/appearance';
import { useAppearance } from '../../state/AppearanceProvider';

/**
 * A liquid glass surface.
 *
 * Everything the surface does to what is behind it happens in ONE
 * backdrop-filter on the element itself: this pane's own lens, then the frost.
 * Keeping it on the element (not on a pseudo-element inside it) is what lets the
 * surface fade, slide and scale without the frost vanishing for the length of the
 * animation, because an element's own opacity never hides its own backdrop.
 *
 * `quiet` is the cheap material for the many small tiles: frost and rim light,
 * no lens.
 *
 * `material`:
 *   regular  the default pane: most of what is behind shows through
 *   thick    menus, dialogs, drawers, toasts: anything that sits over content you
 *            are not reading right now, and has to stay legible over all of it
 */
export const Glass = forwardRef(function Glass(
    { as: Tag = 'div', quiet = false, sheen = true, material = 'regular', className, children, style, ...props },
    ref,
) {
    const { settings, lens } = useAppearance();
    const refracting = lens && !quiet;
    const own = useRef(null);
    const id = `lg${useId().replace(/[^a-zA-Z0-9]/g, '')}`;
    const shape = useShape(own, refracting);

    const setRef = useCallback((node) => {
        own.current = node;
        if (typeof ref === 'function') ref(node);
        else if (ref) ref.current = node;
    }, [ref]);

    // splay is how far in from the edge the bend reaches: at the default the rim
    // is as wide as the shape suggests, lower curls more of the pane
    const rimWidth = shape
        ? Math.max(4, Math.min(shape.bezel * ((1 - settings.splay) / (1 - DEFAULTS.splay)), Math.min(shape.width, shape.height) / 2))
        : 0;
    const map = refracting && shape ? lensMap(shape.width, shape.height, shape.radius, rimWidth) : null;

    return (
        <Tag
            ref={setRef}
            className={cn(
                quiet ? 'glass-quiet' : 'glass',
                material === 'thick' && 'glass-thick',
                map && 'has-lens',
                className,
            )}
            style={map ? { ...style, '--lg-lens': `url(#${id})` } : style}
            {...props}
        >
            {map && (
                <LensFilter
                    id={id}
                    map={map}
                    width={shape.width}
                    height={shape.height}
                    refraction={settings.refraction}
                    dispersion={settings.dispersion}
                />
            )}
            {sheen && <span className="glass-sheen" aria-hidden="true" />}
            {children}
        </Tag>
    );
});

export const MotionGlass = motion.create(Glass);

/**
 * The pane's size and corners, kept current. The lens is drawn for one exact
 * shape: stretched onto another, the rim would bend in the wrong place.
 */
function useShape(ref, active) {
    const [shape, setShape] = useState(null);

    useLayoutEffect(() => {
        const node = ref.current;
        if (!active || !node) {
            setShape(null);
            return undefined;
        }

        let frame = 0;
        const measure = () => {
            frame = 0;
            const width = Math.round(node.offsetWidth);
            const height = Math.round(node.offsetHeight);
            if (!width || !height) return;
            const radius = Math.min(parseFloat(getComputedStyle(node).borderTopLeftRadius) || 0, width / 2, height / 2);
            // the rim is as deep as the corner is round, within reason: a pill
            // curls all the way, a big panel only at its edge
            const bezel = Math.max(10, Math.min(radius * 1.1, 30, Math.min(width, height) / 2));
            setShape((prev) => (
                prev && prev.width === width && prev.height === height && prev.radius === radius
                    ? prev
                    : { width, height, radius, bezel }
            ));
        };

        measure();
        const observer = new ResizeObserver(() => {
            if (!frame) frame = requestAnimationFrame(measure);
        });
        observer.observe(node);
        return () => {
            observer.disconnect();
            if (frame) cancelAnimationFrame(frame);
        };
    }, [ref, active]);

    return shape;
}

/**
 * The lens itself. It runs before the frost: Chromium ignores the displacement
 * of an SVG filter chained after a blur.
 *
 * Dispersion is the same bend run once per colour channel at slightly different
 * strengths: red bends most, blue least, the order a prism puts them in. Because
 * the map is still in the middle, the fringe only ever appears at the rim.
 */
function LensFilter({ id, map, width, height, refraction: amount, dispersion }) {
    // the slider is the bend at the very rim, in px; the map is a signed half-range
    const refraction = amount * 2;
    const spread = dispersion * 0.5;
    return (
        <svg aria-hidden="true" focusable="false" className="glass-defs" width="0" height="0">
            <filter
                id={id}
                x="0" y="0" width={width} height={height}
                filterUnits="userSpaceOnUse"
                primitiveUnits="userSpaceOnUse"
                colorInterpolationFilters="sRGB"
            >
                <feImage
                    href={map}
                    x="0" y="0" width={width} height={height}
                    preserveAspectRatio="none"
                    result="map"
                />
                {spread > 0 ? (
                    <>
                        <feDisplacementMap in="SourceGraphic" in2="map" scale={refraction + spread} xChannelSelector="R" yChannelSelector="G" result="bentR" />
                        <feColorMatrix in="bentR" type="matrix" result="onlyR" values="1 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1 0" />
                        <feDisplacementMap in="SourceGraphic" in2="map" scale={refraction} xChannelSelector="R" yChannelSelector="G" result="bentG" />
                        <feColorMatrix in="bentG" type="matrix" result="onlyG" values="0 0 0 0 0  0 1 0 0 0  0 0 0 0 0  0 0 0 1 0" />
                        <feDisplacementMap in="SourceGraphic" in2="map" scale={Math.max(0, refraction - spread)} xChannelSelector="R" yChannelSelector="G" result="bentB" />
                        <feColorMatrix in="bentB" type="matrix" result="onlyB" values="0 0 0 0 0  0 0 0 0 0  0 0 1 0 0  0 0 0 1 0" />
                        <feBlend in="onlyR" in2="onlyG" mode="screen" result="rg" />
                        <feBlend in="rg" in2="onlyB" mode="screen" />
                    </>
                ) : (
                    <feDisplacementMap in="SourceGraphic" in2="map" scale={refraction} xChannelSelector="R" yChannelSelector="G" />
                )}
            </filter>
        </svg>
    );
}
