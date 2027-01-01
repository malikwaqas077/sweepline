// Captioned walkthrough: Playwright stills joined with ffmpeg.
// From e2e/: PW_CHROME=/usr/bin/google-chrome node ../scripts/record_demo.mjs <base-url> <out.mp4> <docs-folder>
import {execFileSync} from 'node:child_process';
import {mkdtempSync, rmSync, writeFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import {tmpdir} from 'node:os';
import {join, resolve} from 'node:path';
const {chromium} = createRequire(process.cwd() + '/')('@playwright/test');
const base = process.argv[2], out = resolve(process.argv[3]), docs = resolve(process.argv[4]);
const tmp = mkdtempSync(join(tmpdir(), 'sweepline-')), frames = [];
const b = await chromium.launch({executablePath: process.env.PW_CHROME});
const p = await b.newPage({viewport: {width: 1280, height: 720}, deviceScaleFactor: 1.5, colorScheme: 'light'});
async function shot(seconds, text, card) {
  await p.evaluate(([t, c]) => {
    document.getElementById('toast').classList.remove('on');
    const d = document.createElement('div'); d.id = 'cap'; d.textContent = t;
    d.style.cssText = c ? 'position:fixed;inset:0;z-index:99;background:#1f4478;color:#fff;display:flex;align-items:center;justify-content:center;text-align:center;padding:120px;font-size:38px;line-height:1.4;font-weight:600;white-space:pre-line'
      : 'position:fixed;left:0;right:0;bottom:0;z-index:99;background:#0f2140;color:#fff;padding:18px 60px 22px;font-size:23px;line-height:1.4;text-align:center';
    document.body.append(d);
  }, [text, card]);
  await p.waitForTimeout(260);
  const f = join(tmp, `${frames.length}.png`); await p.screenshot({path: f}); frames.push([f, seconds]);
  await p.evaluate(() => document.getElementById('cap').remove());
}
const go = async (page, top) => { await p.goto(base + '#' + page); await p.locator('h1').waitFor(); await p.waitForTimeout(250); await see(top); };
const see = async (text, gap = 16) => { await p.evaluate(([t, g]) => { const e = t && [...document.querySelectorAll('h1,h2')].find(x => x.textContent.includes(t)); scrollTo(0, e ? e.getBoundingClientRect().top + scrollY - g : 0); }, [text, gap]); await p.waitForTimeout(150); };
const wait = t => p.getByText(t).first().waitFor({timeout: 60000});
const give = async (text, button) => { await p.getByLabel(/Reason/).fill(text); await p.getByRole('button', {name: button}).click(); await p.waitForTimeout(900); };
await p.goto(base); await wait('Who answered what'); await p.setViewportSize({width: 1280, height: 1080}); await p.screenshot({path: join(docs, 'study.png')}); await p.setViewportSize({width: 1280, height: 720});
await shot(5, 'SweepLine\n\nFrom a raw survey file to a documented research release', true);
await shot(8, 'A real public study: the same women interviewed for twenty years. PostgreSQL holds every answer.');
await go('load'); await shot(7, 'The 1988 round arrives as a raw file, with invented names, birth dates, postcodes and interviewer notes.');
await p.getByRole('button', {name: 'Load the 1988 file'}).click(); await wait('What happened to'); await see(); await shot(9, 'Identities go to a separate schema. Notes are not loaded, and the phone number and email address in them are reported.');
await go('checks'); await p.getByRole('button', {name: /Years of schooling/}).click(); await p.locator('td', {hasText: 'grade fell'}).waitFor(); await p.screenshot({path: join(docs, 'checks.png')}); await shot(8, 'Ten checks in SQL compare the new round with everything each person said before. This schooling cannot be right.');
await p.getByRole('link', {name: /^Look at/}).click(); await wait('Everything they said'); await shot(8, 'The person\'s whole history, without a name. The research role has no right to read one.');
await p.getByRole('button', {name: 'Correct a value'}).click(); await p.getByLabel(/New value/).fill('12'); await p.getByLabel(/Reason/).fill('Agency confirmed a keying error'); await shot(6, 'A correction needs a reason. The old value is kept.');
await p.getByRole('button', {name: 'Correct it'}).click(); await p.locator('td.fixed').waitFor();
await go('checks');
for (const r of [/Graduate with/, /Value outside/, /A fact that/, /Total work/, /Never married/, /Experience grew/]) { await p.getByRole('button', {name: r}).click(); await p.getByRole('heading', {level: 2, name: r}).waitFor(); await p.getByRole('button', {name: /^Keep [a-z]{12}$/}).first().waitFor(); if (r.source === 'Graduate with') await shot(7, 'These are real. Women recorded as graduates with under 16 years of schooling. Kept, and explained in the user guide.'); const all = p.getByRole('button', {name: /^Keep all/}); await ((await all.count()) ? all : p.getByRole('button', {name: /^Keep [a-z]{12}$/}).first()).click(); await give('Both answers are as given by the participant', 'Keep as deposited'); }
await go('variable/union'); await wait('By year'); await shot(7, 'Every variable shows its history. The union question has no answers in 1975.');
await go('releases'); await p.getByRole('button', {name: 'Make a release'}).click(); await p.getByRole('button', {name: 'Make it'}).click(); await p.getByRole('heading', {name: 'Release 2'}).waitFor({timeout: 90000}); await see('Could someone'); await p.screenshot({path: join(docs, 'releases.png')}); await shot(10, 'Two files. The detailed one holds thousands of records that are the only one of their kind. In the open one, none are.');
await see('Release 2'); await shot(8, 'CSV, Stata, user guide, data dictionary, DDI metadata and SQL, with a list of what changed since the last release.');
await go('access'); await p.getByLabel(/Start of a name/).fill('Ada'); await p.getByRole('button', {name: 'Search'}).click(); await p.getByRole('button', {name: /^Make a copy/}).first().waitFor(); await wait('Searched identities'); await shot(8, 'When someone asks for their own data, it is found, written in plain words and logged.');
await shot(6, 'Answers: US National Longitudinal Survey of Young Women, public extract.\nNames, birth dates and postcodes are invented.\n\nWaqas Ahmad', true);
await b.close();
const list = join(tmp, 'list.txt'); writeFileSync(list, frames.map(([f, s]) => `file '${f}'\nduration ${s}`).join('\n') + `\nfile '${frames.at(-1)[0]}'\n`);
execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', list, '-vf', 'fps=25,scale=1920:1080,format=yuv420p', '-c:v', 'libx264', '-crf', '20', '-movflags', '+faststart', '-t', String(frames.reduce((a, f) => a + f[1], 0)), out]);
rmSync(tmp, {recursive: true}); console.log(out, frames.reduce((a, f) => a + f[1], 0), 'seconds');
