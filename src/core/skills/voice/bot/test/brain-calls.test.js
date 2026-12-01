// the brain takes the bot's calls only from whoever holds the process token

const test = require('node:test');
const assert = require('node:assert');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');

process.env.API_TOKEN = 'per-process-token';
// a proxy in the environment, which a call to this machine must not use
process.env.HTTP_PROXY = 'http://127.0.0.1:9';
process.env.http_proxy = 'http://127.0.0.1:9';
const { postToBrain } = require('../utils/brain');

function listen(handler) {
    const server = http.createServer(handler);
    return new Promise((resolve) => {
        server.listen(0, '127.0.0.1', () => resolve({ server, base: `http://127.0.0.1:${server.address().port}` }));
    });
}

test('a call to the brain carries the bot token and goes straight there', async () => {
    const seen = [];
    const { server, base } = await listen((req, res) => {
        seen.push([req.method, req.url, req.headers.authorization]);
        res.end('{}');
    });
    try {
        await postToBrain('/interrupt', undefined, {}, base);
        await postToBrain('/discord/chat', { message: 'hi' }, {}, base);
    } finally {
        server.close();
    }
    assert.deepEqual(seen, [
        ['POST', '/interrupt', 'Bearer per-process-token'],
        ['POST', '/discord/chat', 'Bearer per-process-token'],
    ]);
});

test('a redirect is not followed with the token', async () => {
    let followed = false;
    const other = await listen((req, res) => { followed = true; res.end('{}'); });
    const brain = await listen((req, res) => {
        res.writeHead(307, { Location: `${other.base}/stolen` });
        res.end();
    });
    try {
        await assert.rejects(postToBrain('/interrupt', undefined, {}, brain.base));
    } finally {
        brain.server.close();
        other.server.close();
    }
    assert.equal(followed, false);
});

test('no call to the brain is made without going through the one helper', () => {
    const root = path.join(__dirname, '..');
    for (const folder of ['classes', 'handlers', 'commands', 'api']) {
        for (const name of fs.readdirSync(path.join(root, folder), { recursive: true })) {
            if (!name.endsWith('.js')) continue;
            const source = fs.readFileSync(path.join(root, folder, name), 'utf8');
            assert.doesNotMatch(source, /require\(['"]axios['"]\)/, `${folder}/${name}`);
        }
    }
});
