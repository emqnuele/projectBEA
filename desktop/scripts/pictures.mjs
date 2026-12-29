/**
 * Draws what the installers show, out of the pages in build/: run it after
 * changing one. It wants a chromium, in CHROMIUM or where playwright keeps its own,
 * and the Inter and JetBrains Mono fonts.
 */
import { writeFileSync } from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { chromium } from 'playwright-core';

const BUILD = path.join(import.meta.dirname, '..', 'build');
// the scales windows offers: the installer takes the one of the screen it is on
const SCALES = [100, 125, 150, 175, 200];

/** A 24 bit bmp, which is what nsis wants for the uninstaller's picture. */
function bmp({ width, height, data }) {
    const row = Math.ceil((width * 3) / 4) * 4;
    const out = Buffer.alloc(54 + row * height);
    out.write('BM');
    out.writeUInt32LE(out.length, 2);
    out.writeUInt32LE(54, 10);
    out.writeUInt32LE(40, 14);
    out.writeInt32LE(width, 18);
    out.writeInt32LE(height, 22);
    out.writeUInt16LE(1, 26);
    out.writeUInt16LE(24, 28);
    for (let y = 0; y < height; y++) {
        for (let x = 0; x < width; x++) {
            const from = (y * width + x) * 4;
            const to = 54 + (height - 1 - y) * row + x * 3;
            out[to] = data[from + 2];
            out[to + 1] = data[from + 1];
            out[to + 2] = data[from];
        }
    }
    return out;
}

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });

async function draw(page, selector, scale) {
    const tab = await browser.newPage({ viewport: { width: 720, height: 720 }, deviceScaleFactor: scale });
    await tab.goto(pathToFileURL(path.join(BUILD, page)).href);
    const png = await tab.locator(selector).screenshot();
    const pixels = await tab.evaluate(async (base64) => {
        const image = await createImageBitmap(await (await fetch(`data:image/png;base64,${base64}`)).blob());
        const canvas = new OffscreenCanvas(image.width, image.height);
        const pen = canvas.getContext('2d');
        pen.drawImage(image, 0, 0);
        const { data } = pen.getImageData(0, 0, image.width, image.height);
        let text = '';
        for (let i = 0; i < data.length; i += 0x8000) text += String.fromCharCode(...data.subarray(i, i + 0x8000));
        return { width: image.width, height: image.height, data: btoa(text) };
    }, png.toString('base64'));
    await tab.close();
    return { png, bmp: bmp({ ...pixels, data: Buffer.from(pixels.data, 'base64') }) };
}

writeFileSync(path.join(BUILD, 'dmg.png'), (await draw('dmg.html', 'body', 1)).png);
writeFileSync(path.join(BUILD, 'dmg@2x.png'), (await draw('dmg.html', 'body', 2)).png);
for (const scale of SCALES) {
    writeFileSync(path.join(BUILD, 'windows', `window-${scale}.png`), (await draw('windows/window.html', '.window', scale / 100)).png);
}
writeFileSync(path.join(BUILD, 'windows', 'side.bmp'), (await draw('windows/window.html', '.side', 1)).bmp);
await browser.close();
