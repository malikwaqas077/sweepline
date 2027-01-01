import {readFileSync} from 'node:fs';
import {expect, test} from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

let errors;
test.beforeEach(async ({page}) => {
  errors = []; page.on('pageerror', e => errors.push(e.message));
  await page.goto('./'); await expect(page.getByRole('heading', {name: 'Young Women study'})).toBeVisible();
});
test.afterEach(() => expect(errors).toEqual([]));
const load88 = async page => { await page.goto('#load'); await page.getByRole('button', {name: 'Load the 1988 file'}).click(); await expect(page.getByRole('heading', {name: /What happened to/})).toBeVisible(); };
const give = async (page, button) => { await page.getByLabel(/Reason/).fill('Confirmed with the survey agency'); await page.getByRole('button', {name: button}).click(); };

test('a new round goes from file to release', async ({page}) => {
  await load88(page);
  await expect(page.getByText('2,272 records loaded for 1988.')).toBeVisible();
  await expect(page.getByText('interviewer_note contains a UK phone number and an email address')).toBeVisible();
  await page.goto('#releases'); await expect(page.getByRole('button', {name: 'Make a release'})).toBeDisabled();
  await page.goto('#checks'); await page.getByRole('button', {name: /Years of schooling went down/}).click(); await expect(page.locator('td', {hasText: 'grade fell from'})).toHaveCount(1);
  await page.getByRole('link', {name: /^Look at/}).click();
  await expect(page.locator('td.mark')).toHaveText('8');
  await page.getByRole('button', {name: 'Correct a value'}).click(); await page.getByLabel(/New value/).fill('12'); await give(page, 'Correct it');
  await expect(page.locator('td.fixed')).toHaveText('12');
  await expect(page.getByRole('heading', {name: 'To decide'})).toHaveCount(0);
  await page.goto('#checks');
  for (const [name, left] of [['Value outside', 24], ['A fact that', 23], ['Total work', 22], ['Graduate with', 2], ['Never married', 1], ['Experience grew', 0]]) {
    await page.getByRole('button', {name: new RegExp(name)}).click(); await expect(page.getByRole('heading', {level: 2, name: new RegExp(name)})).toBeVisible();
    const all = page.getByRole('button', {name: /^Keep all/}), one = page.getByRole('button', {name: /^Keep [a-z]{12}$/}).first();
    await expect(one).toBeVisible(); await ((await all.count()) ? all : one).click(); await give(page, 'Keep as deposited');
    if (left) await expect(page.locator('nav b')).toContainText(String(left)); else await expect(page.locator('nav b')).toHaveCount(0);
  }
  await page.goto('#releases'); await page.getByRole('button', {name: 'Make a release'}).click(); await page.getByRole('button', {name: 'Make it'}).click();
  await expect(page.getByRole('heading', {name: 'Release 2'})).toBeVisible({timeout: 60000});
  await expect(page.getByText('2,272 records added for 1988')).toBeVisible();
  const got = page.waitForEvent('download'); await page.getByRole('button', {name: 'Download open file'}).first().click();
  const file = await got; expect(file.suggestedFilename()).toBe('young_women_release_2_open.zip');
  expect(readFileSync(await file.path()).subarray(0, 2).toString()).toBe('PK');
  await page.goto('#study'); await expect(page.locator('.steps li.done')).toHaveCount(3);
});

test('a bad file says what is wrong and loads nothing', async ({page}) => {
  await page.goto('#load');
  await page.getByLabel(/CSV, .dta or .sav/).setInputFiles({name: 'x.csv', mimeType: 'text/csv', buffer: Buffer.from('study_id,year,hours\nA1,1990,forty\n')});
  await expect(page.locator('#toast')).toContainText('Row 2, hours should be a whole number. Found: forty');
});

test('an empty study accepts a file it has never seen', async ({page}) => {
  await page.getByRole('button', {name: 'Start empty'}).click(); await expect(page.getByRole('heading', {name: 'Empty study'})).toBeVisible();
  await page.goto('#load');
  await page.getByLabel(/CSV, .dta or .sav/).setInputFiles({name: 'mine.csv', mimeType: 'text/csv', buffer: Buffer.from('study_id,year,name,birth_yr,age,hours,mood\nA1,1990,Zoe,1950,40,38,good\nA2,1990,Amy,1950,31,20,bad\n')});
  await expect(page.getByText('2 records loaded for 1990.')).toBeVisible(); await expect(page.getByText('not in the dictionary: mood')).toBeVisible();
  await page.goto('#checks'); await expect(page.getByText('age is 31, birth_yr is 1950')).toBeVisible();
  await page.goto('#variable/hours'); await expect(page.getByRole('img', {name: /Usual hours/})).toBeVisible();
});

test('variables can be searched, and each shows its history', async ({page}) => {
  await page.goto('#variables'); await page.getByLabel('Search').fill('union'); await expect(page.locator('tbody tr')).toHaveCount(2);
  await page.getByRole('link', {name: 'union_entry'}).click(); await expect(page.getByRole('heading', {name: 'How it is made'})).toBeVisible();
  await page.goto('#variable/wage'); await expect(page.getByRole('heading', {name: 'Hourly wage, constant dollars'})).toBeVisible(); await expect(page.getByRole('img')).toBeVisible();
});

test('an access request finds one person and is logged', async ({page}) => {
  await page.goto('#access'); await page.getByLabel(/Start of a name/).fill('Ada'); await page.getByRole('button', {name: 'Search'}).click();
  await page.getByRole('button', {name: /^Make a copy for Ada/}).first().click(); await page.getByLabel(/Reason/).fill('Letter received, passport seen');
  const got = page.waitForEvent('download'); await page.getByRole('button', {name: 'Make the copy'}).click(); expect((await got).suggestedFilename()).toMatch(/^data_copy_YW\d{5}\.zip$/);
  await expect(page.getByText(/Letter received, passport seen/)).toBeVisible(); await expect(page.getByText('Searched identities for “Ada”')).toBeVisible();
});

test('names are treated as text', async ({page}) => {
  await page.getByLabel('Your name in the history').fill('<img src=x onerror=alert(1)>'); await load88(page);
  await page.goto('#study'); await expect(page.getByText('<img src=x onerror=alert(1)>').first()).toBeVisible();
});

for (const scheme of ['light', 'dark']) test(`accessible in ${scheme} mode, and fits a phone`, async ({page}) => {
  await page.emulateMedia({colorScheme: scheme, reducedMotion: 'reduce'}); await load88(page);
  for (const [to, sign] of [['study', 'Who answered what, and when'], ['load', 'Rounds'], ['checks', 'All checks'], ['variables', 'Variables'], ['variable/union', 'By year'], ['variable/wage', 'By year'], ['releases', 'Could someone be picked out?'], ['access', 'Who looked']]) {
    await page.goto('#' + to); await expect(page.getByRole('heading', {name: sign, exact: true})).toBeVisible();
    await expect(page.locator('#toast')).not.toHaveClass(/on/);
    const r = await new AxeBuilder({page}).analyze(); expect(r.violations.map(v => `${to}: ${v.id} ${v.nodes[0].target}`)).toEqual([]);
    await page.setViewportSize({width: 375, height: 800}); expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375); await page.setViewportSize({width: 1280, height: 900});
  }
});
