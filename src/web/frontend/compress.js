import { readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { brotliCompressSync, constants, gzipSync } from 'node:zlib';

/** Text shrinks to a third. Fonts and pictures are compressed already, and a tiny file gains nothing. */
export const worthIt = (name, size) => size >= 1024 && /\.(js|css|svg|json)$/.test(name);

/**
 * Leaves `x.js.br` and `x.js.gz` beside every `x.js` of the build, for `src/web/built.py`
 * to send. Done here once, at the best quality, instead of by her at every request.
 */
export function compress() {
    let out = '';
    return {
        name: 'bea-compress',
        apply: 'build',
        configResolved(config) { out = join(config.root, config.build.outDir, config.build.assetsDir); },
        closeBundle() {
            for (const name of readdirSync(out)) {
                const file = join(out, name);
                const content = readFileSync(file);
                if (!worthIt(name, content.length)) continue;
                writeFileSync(`${file}.gz`, gzipSync(content, { level: 9 }));
                writeFileSync(`${file}.br`, brotliCompressSync(content, {
                    params: { [constants.BROTLI_PARAM_SIZE_HINT]: content.length },
                }));
            }
        },
    };
}
