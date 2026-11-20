// Read what the display offers, and say which instrument each number came from.
//
//   node tests/browser/screen_geometry.mjs [--no-browser]
//
// Two instruments, kept apart in the JSON on stdout:
//
//   os        the operating system's own list of screens (Windows: the .NET
//             Screen list and the video controller modes, asked through
//             PowerShell; read-only queries).  This is the monitor.
//   headless  what headless Chrome reports for window.screen.  That is Chrome's
//             own emulated window, NOT the monitor; it is printed so the two
//             cannot be mistaken for each other, and never used as the screen.
//
// A value no instrument here measured is "not_verified", never filled in: the
// device pixel ratio a headed browser would report is one (the scale under
// os.scale_estimate is derived from two OS numbers and labelled as derived).
//
// Exit 0 when the OS reading succeeded; 6 when it could not be made (another
// platform, or the query failed) -- the report then says not_verified; 2 for bad
// arguments.  Writes nothing.
import {spawnSync} from 'node:child_process';
import {open} from './cdp.mjs';

const args = process.argv.slice(2);
if (args.some(a => a !== '--no-browser')) {
  console.error('usage: screen_geometry.mjs [--no-browser]');
  process.exit(2);
}

const QUERY = `
Add-Type -AssemblyName System.Windows.Forms
$screens = @([System.Windows.Forms.Screen]::AllScreens | ForEach-Object {
  [pscustomobject]@{ primary = $_.Primary;
    bounds = @{ x = $_.Bounds.X; y = $_.Bounds.Y; width = $_.Bounds.Width; height = $_.Bounds.Height };
    working_area = @{ x = $_.WorkingArea.X; y = $_.WorkingArea.Y; width = $_.WorkingArea.Width; height = $_.WorkingArea.Height } } })
$modes = @(Get-CimInstance Win32_VideoController | Where-Object { $_.CurrentHorizontalResolution } | ForEach-Object {
  [pscustomobject]@{ width = $_.CurrentHorizontalResolution; height = $_.CurrentVerticalResolution; refresh_hz = $_.CurrentRefreshRate } })
[pscustomobject]@{ screens = $screens; video_modes = $modes } | ConvertTo-Json -Depth 5 -Compress
`;

function readOs() {
  if (process.platform !== 'win32')
    return {status: 'not_verified', reason: `no OS screen query implemented for ${process.platform}`};
  for (const shell of ['powershell.exe', 'pwsh.exe']) {
    const run = spawnSync(shell, ['-NoProfile', '-NonInteractive', '-Command', QUERY],
      {encoding: 'utf8', timeout: 30000});
    if (run.status !== 0 || !run.stdout) continue;
    try {
      const data = JSON.parse(run.stdout);
      const screens = [].concat(data.screens || []);
      const modes = [].concat(data.video_modes || []);
      if (!screens.length) continue;
      let scale = {status: 'not_verified',
        reason: 'needs exactly one screen and one video mode to derive'};
      if (screens.length === 1 && modes.length === 1 && screens[0].bounds.width > 0) {
        scale = {status: 'derived', value: modes[0].width / screens[0].bounds.width,
          basis: 'video mode width / screen bounds width; the bounds are as reported to a '
            + 'process that is not DPI aware'};
      }
      return {status: 'measured', instrument: `${shell}: System.Windows.Forms.Screen, `
        + 'Win32_VideoController', screens, video_modes: modes, scale_estimate: scale,
        note: 'bounds and working_area are in the units the OS reports to a process that '
          + 'is not DPI aware (scaled pixels when display scaling is on); video_modes are '
          + 'the physical modes'};
    } catch { /* try the next shell */ }
  }
  return {status: 'not_verified', reason: 'the PowerShell screen query did not return JSON'};
}

async function readHeadless() {
  let session;
  try {
    session = await open({});
    const value = await session.evaluate(`({width: screen.width, height: screen.height,
      availWidth: screen.availWidth, availHeight: screen.availHeight,
      devicePixelRatio: window.devicePixelRatio})`);
    return {status: 'measured', is_the_monitor: false,
      note: "headless Chrome's own emulated window, not the monitor", ...value};
  } catch (error) {
    return {status: 'not_verified', reason: error.message};
  } finally {
    if (session) await session.close();
  }
}

const os = readOs();
const headless = args.includes('--no-browser')
  ? {status: 'not_verified', reason: 'not asked (--no-browser)'} : await readHeadless();
console.log(JSON.stringify({os, headless,
  headed_device_pixel_ratio: {status: 'not_verified',
    reason: 'no headed browser was asked; a headless one reports its own emulation'}},
  null, 2));
process.exit(os.status === 'measured' ? 0 : 6);
