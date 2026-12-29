import React, { useEffect, useState } from 'react';
import { rest } from '../../lib/rest';
import { useAppearance } from '../../state/AppearanceProvider';
import Silk from './vendor/Silk';

// Every pane of glass blurs this again on each frame it draws, on a computer that may be
// running a game: few frames, at half the resolution, which soft folds do not show.
const FPS = 24;
const RESOLUTION = 0.5;

const DARK = { ground: '#181a22', trace: 0.24, sheen: '#dfe6ff', depth: 0.7, strength: 0.62 };
const LIGHT = { ground: '#f1f2f7', trace: 0.1, sheen: '#ffffff', depth: 0.2, strength: 0.6 };

function mix(hex, into, amount) {
    const channel = (colour, at) => parseInt(colour.slice(at, at + 2), 16);
    return `#${[1, 3, 5].map((at) => Math.round(channel(into, at) + (channel(hex, at) - channel(into, at)) * amount)
        .toString(16).padStart(2, '0')).join('')}`;
}

/** Whether nobody is looking, as state. */
function useResting() {
    const [resting, setResting] = useState(() => rest().resting());
    useEffect(() => rest().subscribe(setResting), []);
    return resting;
}

/**
 * The ground the glass sits on.
 *
 * A flat fill gives refraction nothing to bend, so behind everything there are slow
 * folds of silk, nearly neutral with a trace of the chosen accent. They never answer the
 * pointer, and a scrim keeps them under the text that sits on the ground itself. They
 * stand still while nobody looks, and with reduced motion. Without WebGL it is the plain
 * ground.
 */
export function Backdrop() {
    const { settings } = useAppearance();
    const resting = useResting();
    const light = settings.theme === 'light';
    const tone = light ? LIGHT : DARK;

    return (
        <div aria-hidden="true" className="pointer-events-none fixed inset-0 -z-10 overflow-hidden bg-bg">
            {settings.backdrop && (
                <>
                    <Silk
                        style={{ opacity: tone.strength }}
                        color={mix(settings.accent, tone.ground, tone.trace)}
                        sheenColor={mix(settings.accent, tone.sheen, 0.5)}
                        lightMode={light}
                        speed={1.6}
                        scale={0.85}
                        rotation={0.15}
                        depth={tone.depth}
                        sheen={0.28}
                        glow={0.18}
                        ripple={0.35}
                        noiseIntensity={0.35}
                        mouseInteraction={false}
                        clickRipple={false}
                        intro={false}
                        paused={resting}
                        dpr={RESOLUTION}
                        fps={FPS}
                    />
                    <div className="backdrop-scrim absolute inset-0" />
                </>
            )}
        </div>
    );
}
