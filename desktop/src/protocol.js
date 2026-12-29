/** What the engine and the installer say on stdout: src/desktop.py and tools/bootstrap.py. */
const MARK = '@bea ';

/** Splits a stream into lines, whole ones only. Returns the function to feed it with. */
export function lines(tell) {
    let rest = '';
    return (chunk) => {
        const parts = (rest + chunk).split('\n');
        rest = parts.pop();
        for (const line of parts) tell(line.replace(/\r$/, ''));
    };
}

/** The event in a line, or null for anything else that was printed. */
export function read(line) {
    if (!line.startsWith(MARK)) return null;
    try {
        const said = JSON.parse(line.slice(MARK.length));
        return typeof said?.event === 'string' ? said : null;
    } catch {
        return null;
    }
}
