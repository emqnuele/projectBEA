/**
 * A timer that goes easy on a tab nobody is looking at.
 *
 * Hidden, it runs every `hiddenEvery` ms, or not at all without one. Coming
 * back runs it at once, so the screen is never left showing the old answer.
 */
export function pollWhileVisible(run, every, { hiddenEvery = 0, doc = document } = {}) {
    let last = Date.now();
    const go = () => { last = Date.now(); run(); };
    const timer = setInterval(() => {
        if (!doc.hidden || (hiddenEvery && Date.now() - last >= hiddenEvery)) go();
    }, every);
    const onChange = () => { if (!doc.hidden) go(); };
    doc.addEventListener('visibilitychange', onChange);
    return () => {
        clearInterval(timer);
        doc.removeEventListener('visibilitychange', onChange);
    };
}
