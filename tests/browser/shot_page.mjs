// Screenshot any local page or file at a list of viewport sizes, and say whether
// it overflows sideways at each.  For checking a layout before showing it.
//
//   node tests/browser/shot_page.mjs <url-or-file> <out-dir> <WxH[@scale]> [<WxH[@scale]> ...]
//        [--wait-selector CSS] [--full-page] [--timeout-ms N]
//
// One PNG per size (shot-<W>x<H>[@<scale>].png) in <out-dir>, which must exist.
// JSON on stdout: per size the PNG with its sha256, innerWidth, scrollWidth and
// overflow_x (scrollWidth > innerWidth); for a file input, the file's sha256.
// The page is loaded once and resized with Emulation.setDeviceMetricsOverride;
// "ready" is document.readyState === 'complete' plus the selector when given.
// The input is never written: an <out-dir> that would put a PNG on top of the
// input file is refused.
//
// Exit 0; 5 when any size overflows horizontally; 2 for bad arguments, a page
// that did not become ready, or Chrome not starting.
//
// These sizes are emulated viewports.  They say how the page lays out at that
// size, not what the owner's monitor is: screen_geometry.mjs reads that.
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {open, sleep} from './cdp.mjs';

const USAGE = 'usage: shot_page.mjs <url-or-file> <out-dir> <WxH[@scale]> [...] '
  + '[--wait-selector CSS] [--full-page] [--timeout-ms N]';
const fail = message => { console.error(`shot_page: ${message}`); process.exit(2); };
const sha256 = bytes => crypto.createHash('sha256').update(bytes).digest('hex');

const positional = [];
let selector = null, fullPage = false, timeoutMs = 30000;
const argv = process.argv.slice(2);
for (let i = 0; i < argv.length; i++) {
  if (argv[i] === '--wait-selector') selector = argv[++i];
  else if (argv[i] === '--full-page') fullPage = true;
  else if (argv[i] === '--timeout-ms') timeoutMs = Number(argv[++i]);
  else if (argv[i].startsWith('--')) fail(`unknown option ${argv[i]}\n${USAGE}`);
  else positional.push(argv[i]);
}
const [target, outDir, ...sizeArgs] = positional;
if (!target || !outDir || !sizeArgs.length) fail(USAGE);
if (selector === undefined || !(timeoutMs > 0)) fail(USAGE);

const sizes = sizeArgs.map(text => {
  const match = /^(\d{2,5})x(\d{2,5})(?:@(\d+(?:\.\d+)?))?$/.exec(text);
  if (!match) fail(`size ${JSON.stringify(text)} is not WxH or WxH@scale`);
  return {label: text, width: Number(match[1]), height: Number(match[2]),
          scale: Number(match[3] || 1)};
});
if (!fs.existsSync(outDir) || !fs.statSync(outDir).isDirectory())
  fail(`out-dir ${outDir} is not an existing directory`);

let url, source;
if (/^(https?|file):\/\//i.test(target)) {
  url = target;
  source = {url, sha256: null, note: 'a URL: no file to hash'};
} else {
  if (!fs.existsSync(target) || !fs.statSync(target).isFile()) fail(`${target} is not a file`);
  const resolved = path.resolve(target);
  url = pathToFileURL(resolved).href;
  source = {path: resolved, url, sha256: sha256(fs.readFileSync(resolved))};
}
const outputs = sizes.map(size => path.resolve(outDir, `shot-${size.label}.png`));
if (source.path && outputs.some(out => out.toLowerCase() === source.path.toLowerCase()))
  fail('a screenshot would overwrite the input; an input is never written');

let session;
let code = 0;
try {
  session = await open({width: sizes[0].width, height: sizes[0].height});
  await session.send('Page.navigate', {url});
  const ready = `document.readyState === 'complete'`
    + (selector ? ` && !!document.querySelector(${JSON.stringify(selector)})` : '');
  const deadline = Date.now() + timeoutMs;
  let isReady = false;
  while (Date.now() < deadline) {
    try { isReady = await session.evaluate(ready); } catch { isReady = false; }
    if (isReady) break;
    await sleep(150);
  }
  if (!isReady) throw new Error(`the page did not become ready within ${timeoutMs} ms`
    + (selector ? ` (waiting for ${selector})` : ''));
  const loaded = await session.evaluate('location.href');
  if (/^chrome-error:/.test(loaded)) throw new Error(`the page did not load: ${url}`);
  const shots = [];
  for (const [index, size] of sizes.entries()) {
    await session.send('Emulation.setDeviceMetricsOverride', {width: size.width,
      height: size.height, deviceScaleFactor: size.scale, mobile: false});
    await sleep(400);
    const measured = await session.evaluate(`({innerWidth: window.innerWidth,
      innerHeight: window.innerHeight, devicePixelRatio: window.devicePixelRatio,
      scrollWidth: document.documentElement.scrollWidth,
      scrollHeight: document.documentElement.scrollHeight})`);
    const shot = await session.send('Page.captureScreenshot',
      {format: 'png', captureBeyondViewport: fullPage});
    const png = Buffer.from(shot.data, 'base64');
    fs.writeFileSync(outputs[index], png);
    const overflow = measured.scrollWidth > measured.innerWidth;
    if (overflow) code = 5;
    shots.push({size: size.label, width: size.width, height: size.height, scale: size.scale,
      ...measured, overflow_x: overflow,
      overflow_px: Math.max(0, measured.scrollWidth - measured.innerWidth),
      png: outputs[index], png_sha256: sha256(png), png_bytes: png.length});
  }
  console.log(JSON.stringify({source, wait_selector: selector, full_page: fullPage,
    viewport_basis: 'emulated in headless Chrome; not a reading of any monitor',
    overflow_sizes: shots.filter(s => s.overflow_x).map(s => s.size), shots}, null, 2));
} catch (error) {
  console.error(`shot_page: ${error.message}`);
  code = 2;
} finally {
  if (session) await session.close();
}
process.exit(code);
