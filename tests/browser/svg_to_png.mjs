// Rasterise a board SVG (kicad_fusion.review.snapshot) for an image viewer.
//
//   node svg_to_png.mjs <in.svg> <out.png> [width-px]
//
// Headless Chrome's own --screenshot; a dark page behind the plot so thin
// tracks stay visible.  Read-only on the SVG.
import fs from 'node:fs';
import path from 'node:path';
import {spawnSync} from 'node:child_process';

const [svgPath, outPath, widthArg] = process.argv.slice(2);
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const svg = fs.readFileSync(svgPath, 'utf8');
const box = /viewBox="([-\d.]+) ([-\d.]+) ([\d.]+) ([\d.]+)"/.exec(svg);
const width = Number(widthArg || 1800);
const height = box ? Math.ceil(width * Number(box[4]) / Number(box[3])) : Math.ceil(width * 0.4);
const page = path.join(path.dirname(path.resolve(outPath)), path.basename(outPath) + '.html');
fs.writeFileSync(page, `<html><body style="margin:0;background:#111">` +
  `<img src="file:///${path.resolve(svgPath).replace(/\\/g, '/')}" style="width:${width}px;height:${height}px;display:block"></body></html>`);
const profile = fs.mkdtempSync(path.join(path.dirname(path.resolve(outPath)), 'chrome-'));
const run = spawnSync(CHROME, ['--headless=new', '--disable-gpu', '--hide-scrollbars',
  `--window-size=${width},${height}`, `--screenshot=${path.resolve(outPath)}`,
  `--user-data-dir=${profile}`, '--allow-file-access-from-files',
  'file:///' + page.replace(/\\/g, '/')], {stdio: 'pipe', timeout: 60000});
fs.rmSync(profile, {recursive: true, force: true});
fs.rmSync(page, {force: true});
if (!fs.existsSync(outPath)) { console.error(String(run.stderr)); process.exit(2); }
console.log(JSON.stringify({png: outPath, width, height}));
