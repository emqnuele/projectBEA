/**
 * The only springs the interface uses.
 *
 * Every one is critically damped (no bounce): a pill that follows your click, a
 * dialog that arrives, a toast that slides in should settle, not wobble. Nothing
 * here is thrown by a gesture, and overshoot without momentum behind it reads as
 * a toy. They differ only in how quickly they get there, which is the one thing
 * that should change with the size of what moves.
 *
 * Before this, a dozen hand-tuned stiffness/damping pairs gave every surface a
 * slightly different feel, some of them with a visible wobble.
 */

/** Small things that follow the pointer: the selection pill, a switch, a tab. */
export const SNAP = Object.freeze({ type: 'spring', bounce: 0, duration: 0.28 });

/** Indicators and rows that move into place. */
export const SETTLE = Object.freeze({ type: 'spring', bounce: 0, duration: 0.38 });

/** Whole surfaces arriving: dialogs, toasts, the unsaved-changes bar. */
export const SURFACE = Object.freeze({ type: 'spring', bounce: 0, duration: 0.42 });

/**
 * A surface's way in and its way out are the same path: it leaves the way it
 * came, so you can tell where it went.
 */
export function riseFrom(distance = 12, scale = 0.985) {
    const away = { opacity: 0, y: distance, scale };
    return { initial: away, animate: { opacity: 1, y: 0, scale: 1 }, exit: away };
}
