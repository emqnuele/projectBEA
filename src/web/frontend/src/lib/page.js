import { createElement, useEffect, useState } from 'react';

/**
 * A page in its own chunk that can be sent for ahead. `Waiting` is its shape meanwhile.
 *
 * Not React's `lazy`: under `Suspense` a skeleton that was shown stays for 300 ms even
 * when the page arrives in ten, and it is shown once even for a page that is already here.
 */
export function page(load, Waiting = null) {
    let ready = null;
    const send = () => load().then((module) => { ready = module.default; });
    function Page(props) {
        const [Screen, setScreen] = useState(() => ready);
        useEffect(() => {
            if (Screen) return undefined;
            let here = true;
            const arrived = () => { if (here) setScreen(() => ready); };
            // thrown while drawing, where react looks for it, as `lazy` does
            const failed = (error) => { if (here) setScreen(() => { throw error; }); };
            send().then(arrived, failed);
            return () => { here = false; };
        }, [Screen]);
        if (Screen) return createElement(Screen, props);
        return Waiting && createElement(Waiting);
    }
    Page.preload = () => (ready ? Promise.resolve() : send().catch(() => { /* asked again when it is opened */ }));
    return Page;
}
