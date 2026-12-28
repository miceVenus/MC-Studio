'use strict';
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');

function resolveDriver() {
  const paths = [__dirname, path.dirname(process.execPath), path.resolve(path.dirname(process.execPath), '..')];
  return require.resolve('playwright', {paths});
}

async function launch(choices) {
  const {chromium} = require(resolveDriver());
  let failure;
  for (const choice of choices) {
    const opts = choice.executable_path ? {executablePath: choice.executable_path} : choice;
    try {
      return await chromium.launch({...opts, headless: true, args: ['--disable-background-networking', '--disable-extensions']});
    } catch (err) {
      failure = err;
    }
  }
  throw failure;
}

async function render(q) {
  if (!['vfx', 'world'].includes(q.studio)) throw Error('Unknown application');
  const entry = path.resolve(__dirname, q.studio === 'vfx' ? '../VFXStudio/index.html' : '../WorldStudio/index.html');
  const browser = await launch(q.browsers).catch(err => {
    throw Object.assign(new Error(err.message.split('\n')[0]), {code: 'browser_unavailable'});
  });
  try {
    const opts = q.options || {};
    async function one(data, camera) {
      const page = await browser.newPage({viewport: {width: 1320, height: 820}});
      const errors = [];
      page.on('pageerror', e => errors.push(e.message));
      await page.route(/^https?:/, r => r.abort());
      await page.addInitScript({path: path.join(__dirname, 'capture-page.js')});
      await page.addInitScript(d => { window.STUDIO_SOURCE = d; }, data);
      await page.goto(pathToFileURL(entry).href);
      if (errors.length) throw Error(errors.join('; '));
      const result = await page.evaluate(o => window.studioCaptureFrame(o), {...opts, camera});
      if (errors.length) throw Error(errors.join('; '));
      return {page, result};
    }
    const {page, result} = await one(q.source, opts.camera);
    if (opts.pixel) return result;
    let other;
    if (q.reference) {
      const r = await one(q.reference, result.camera);
      other = r.result;
      await r.page.close();
    }
    const measured = await page.evaluate(m => window.studioCaptureMetrics(m), {a: result.png, b: other?.png});
    const {png, ...stats} = measured;
    if (opts.diagnostic) result.driver = {backend: 'node', version: browser.version()};
    return {...result, png: png ?? result.png, pixels: stats, other: other?.details};
  } finally {
    await browser.close();
  }
}

(async () => {
  try {
    const request = JSON.parse(fs.readFileSync(0, 'utf8'));
    if (request.action === 'probe') {
      let playwright = null;
      try { playwright = resolveDriver(); } catch {}
      process.stdout.write(JSON.stringify({ok: true, result: {version: process.versions.node, playwright}}));
      return;
    }
    process.stdout.write(JSON.stringify({ok: true, result: await render(request)}));
  } catch (e) {
    process.stdout.write(JSON.stringify({ok: false, error: e.message.slice(0, 2000), code: e.code}));
    process.exitCode = 1;
  }
})();
