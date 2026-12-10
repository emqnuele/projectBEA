/**
 * The tests run without `npm ci`, so packages that only draw things (icons)
 * are not there. Any import of `lucide-react` resolves to a stand in that
 * exports exactly the names the importing file asks for, each a component
 * that renders nothing. What is tested stays pure: data in, data out.
 */

import { register } from 'node:module';

const hooks = `
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const STUBBED = new Set(['lucide-react']);

export async function resolve(specifier, context, next) {
    if (STUBBED.has(specifier) && context.parentURL) {
        return {
            url: 'stub:' + specifier + '?from=' + encodeURIComponent(context.parentURL),
            shortCircuit: true,
        };
    }
    return next(specifier, context);
}

export async function load(url, context, next) {
    if (!url.startsWith('stub:')) return next(url, context);
    const [head, query] = url.slice(5).split('?from=');
    const parent = readFileSync(fileURLToPath(decodeURIComponent(query)), 'utf8');
    const names = new Set();
    const pattern = new RegExp("import\\\\s*\\\\{([^}]*)\\\\}\\\\s*from\\\\s*['\\"]" + head + "['\\"]", 'g');
    for (const match of parent.matchAll(pattern)) {
        for (const part of match[1].split(',')) {
            const name = part.split(/\\s+as\\s+/)[0].trim();
            if (name) names.add(name);
        }
    }
    const source = [...names].map((n) => 'export const ' + n + ' = () => null;').join('\\n');
    return { format: 'module', source, shortCircuit: true };
}
`;

register('data:text/javascript,' + encodeURIComponent(hooks));
