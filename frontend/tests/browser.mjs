import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { chromium, devices } from 'playwright'

const frontend = fileURLToPath(new URL('../', import.meta.url))
const backend = resolve(frontend, '../backend')
const temp = await mkdtemp(join(tmpdir(), 'evidence-browser-'))
const root = join(temp, 'fixture')
const python = process.env.EVIDENCE_TEST_PYTHON || join(backend, '.venv/bin/python')
const children = []
let browser

const pages = createServer(async (request, response) => {
  const path = request.url
  const asset = /^\/project\/assets\/([\w.-]+\.(?:js|css))$/.exec(path)
  const file = path === '/project/' ? 'index.html' : asset ? join('assets', asset[1]) : null
  if (!file) { response.writeHead(404).end(); return }
  const type = file.endsWith('.css') ? 'text/css' : file.endsWith('.js') ? 'text/javascript' : 'text/html'
  try { response.writeHead(200, { 'Content-Type': type }).end(await readFile(join(frontend, 'dist', file))) }
  catch { response.destroy() }
})

async function listen(server) {
  await new Promise((done, reject) => server.once('error', reject).listen(0, '127.0.0.1', done))
  return server.address().port
}

try {
  const shell = 'http://127.0.0.1:' + await listen(pages)
  const spare = createServer()
  const port = await listen(spare)
  await new Promise((done) => spare.close(done))
  const origin = 'http://127.0.0.1:' + port
  const synthetic = spawnSync(python, ['-m', 'app.synthetic', root], { cwd: backend, stdio: 'inherit' })
  assert.equal(synthetic.status, 0, 'Fixture setup')
  const env = {
    PATH: process.env.PATH, APP_ENV: 'synthetic', AUTH_MODE: 'dev',
    APP_DATA_ROOT: join(root, 'state'), APP_PHOTOS_ROOT: join(root, 'photos'),
    APP_REFERENCES_ROOT: join(root, 'references'), APP_PORT: String(port),
    ALLOWED_WEB_ORIGINS: origin + ',' + shell,
  }
  for (const module of ['app.main', 'app.worker']) {
    children.push(spawn(python, ['-m', module], { cwd: backend, env, stdio: 'inherit' }))
  }
  let ready = false
  for (let attempt = 0; attempt < 50 && !ready; attempt++) {
    ready = (await fetch(origin + '/api/v1/health').catch(() => null))?.ok === true
    if (!ready) await new Promise((done) => setTimeout(done, 100))
  }
  assert(ready, 'Local synthetic API started')

  browser = await chromium.launch()
  const page = await browser.newPage(devices['Pixel 7'])
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const apiRequests = []
  page.on('request', (request) => { if (request.url().includes('/api/v1/')) apiRequests.push(request.url()) })
  await page.goto(shell + '/project/#timeline')
  await page.getByRole('heading', { name: 'Connect to your library' }).waitFor()
  await page.reload()
  await page.getByRole('button', { name: 'Connect', exact: true }).waitFor()
  assert.deepEqual(apiRequests, [], 'Pages did not contact an API before Connect')
  await page.route(origin + '/api/v1/health', (route) => route.abort())
  await page.getByLabel('Private backend address').fill(origin)
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  await page.getByRole('alert').getByText(/open the private address directly/).waitFor()
  await page.unroute(origin + '/api/v1/health')
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  await page.getByRole('heading', { name: 'Event timeline' }).waitFor()
  await page.getByText('Synthetic library · Generated examples').waitFor()

  await page.goto(origin + '/')
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  await page.getByRole('link', { name: 'Setup', exact: true }).click()
  await page.getByRole('button', { name: 'Confirm display names' }).click()
  await page.getByText('Names confirmed').waitFor()
  await page.getByRole('link', { name: 'Timeline', exact: true }).click()
  await page.getByRole('button', { name: 'Scan photos' }).click()
  await page.getByText('4 of 4 files processed').waitFor()
  await page.getByRole('heading', { name: 'Latest processed photos' }).waitFor()
  const scanOutput = page.getByRole('region', { name: 'Import progress' })
  await scanOutput.getByRole('img', { name: 'Processed photo' }).first().waitFor()
  assert.equal(await scanOutput.getByText('Sitting beside a table', { exact: true }).count(), 4)
  await page.getByRole('button', { name: /14 February 2025.*2 photos/ }).click()
  await page.getByRole('heading', { name: 'Event context' }).waitFor()
  assert.equal(await page.getByLabel('Where specifically were you?').count(), 1)
  assert.equal(await page.getByLabel('What were you doing together here?').count(), 1)
  await page.getByRole('img', { name: 'Event photo 1' }).waitFor()
  await page.getByLabel('Where specifically were you?').fill('Example Cafe')
  await page.getByRole('button', { name: 'Save answers' }).click()
  await page.getByText('User confirmed').waitFor()
  await page.getByRole('button', { name: 'Skip / Not sure' }).click()
  await page.getByText('Skipped', { exact: true }).waitFor()
  await page.getByRole('button', { name: 'Reopen activity' }).click()
  await page.getByLabel('What were you doing together here?').fill('Lunch together')
  await page.getByRole('button', { name: 'Save & next' }).click()
  await page.getByRole('heading', { name: '21 February 2025' }).waitFor()
  await page.getByRole('link', { name: 'Back to timeline' }).click()
  await page.getByRole('button', { name: /14 February 2025.*Context reviewed/ }).click()
  const drafts = page.locator('.caption').filter({ hasText: 'Lunch together — Example Cafe' })
  await drafts.first().waitFor()
  assert.equal(await drafts.count(), 2)
  assert.equal(await page.getByLabel('Where specifically were you?').count(), 0)
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'No mobile horizontal overflow')
  assert.deepEqual(errors, [])
  console.log('Synthetic mobile browser smoke passed (Pages and same-origin)')
} finally {
  await browser?.close()
  await Promise.all(children.map((child) => new Promise((done) => {
    if (child.exitCode !== null || child.signalCode !== null) { done(); return }
    child.once('exit', done)
    child.kill()
  })))
  pages.close()
  await rm(temp, { recursive: true, force: true })
}
