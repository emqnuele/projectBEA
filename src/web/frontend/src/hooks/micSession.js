/**
 * Which opening of the microphone is the current one.
 *
 * Getting the microphone is asynchronous, and it can be closed or asked for
 * again while the browser is still deciding. Each opening takes a ticket; only
 * the newest ticket of a session that has not been closed may keep its stream.
 */

export function createMicSession() {
    let current = 0;
    return {
        open() {
            current += 1;
            return current;
        },
        close() {
            current += 1;
        },
        isCurrent(ticket) {
            return ticket === current;
        },
    };
}
