/**
 * Puts the uv of this machine (or of `--platform os-arch`) in vendor/uv, where
 * electron-builder takes it from. Pinned and checked: it runs on the computer
 * of everybody who installs her.
 */
import { createHash } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, readdirSync, renameSync, rmSync, statSync, writeFileSync } from 'node:fs';
import path from 'node:path';

const VERSION = '0.14.0';
// electron-builder's names for a platform
const BUILDS = {
    'win-x64': ['uv-x86_64-pc-windows-msvc.zip', '4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f'],
    'mac-arm64': ['uv-aarch64-apple-darwin.tar.gz', '9f29a3f22aff771cb5695eb5e3f77e359177e6d09ea0278b0aa3928ec6b63fb1'],
    'linux-x64': ['uv-x86_64-unknown-linux-gnu.tar.gz', '5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9'],
};

const here = `${{ win32: 'win', darwin: 'mac' }[process.platform] || 'linux'}-${process.arch}`;
const asked = process.argv.indexOf('--platform');
const platform = asked > 0 ? process.argv[asked + 1] : here;
const build = BUILDS[platform];
if (!build) {
    console.error(`There is no build of her app for ${platform}: only ${Object.keys(BUILDS).join(', ')}.`);
    process.exit(1);
}

const [name, sha256] = build;
const root = path.join(import.meta.dirname, '..', 'vendor');
const target = path.join(root, 'uv', platform);
const program = platform.startsWith('win') ? 'uv.exe' : 'uv';
const stamp = path.join(root, `${platform}.sha256`);

if (existsSync(path.join(target, program)) && existsSync(stamp) && readFileSync(stamp, 'utf8') === sha256) {
    process.exit(0);
}

console.log(`uv ${VERSION} for ${platform}`);
const answer = await fetch(`https://github.com/astral-sh/uv/releases/download/${VERSION}/${name}`);
if (!answer.ok) throw new Error(`${name}: ${answer.status}`);
const archive = Buffer.from(await answer.arrayBuffer());
const got = createHash('sha256').update(archive).digest('hex');
if (got !== sha256) throw new Error(`${name} is not the file that was pinned: ${got}`);

const scratch = path.join(root, `.${platform}`);
rmSync(scratch, { recursive: true, force: true });
mkdirSync(scratch, { recursive: true });
writeFileSync(path.join(scratch, name), archive);
if (name.endsWith('.zip') && process.platform !== 'win32') {
    execFileSync('unzip', ['-q', name], { cwd: scratch });
} else {
    // windows has a tar of its own that reads zips; the one git brings does not
    const tar = process.platform === 'win32' ? path.join(process.env.SystemRoot, 'System32', 'tar.exe') : 'tar';
    execFileSync(tar, ['-xf', name], { cwd: scratch });
}

const find = (folder) => readdirSync(folder).map((entry) => path.join(folder, entry))
    .flatMap((entry) => (statSync(entry).isDirectory() ? find(entry) : [entry]))
    .find((entry) => path.basename(entry) === program);
const found = find(scratch);
if (!found) throw new Error(`there is no ${program} in ${name}`);
rmSync(target, { recursive: true, force: true });
mkdirSync(target, { recursive: true });
renameSync(found, path.join(target, program));
rmSync(scratch, { recursive: true, force: true });
writeFileSync(stamp, sha256);
