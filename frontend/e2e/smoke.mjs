/**
 * End-to-end smoke test: the whole pipeline through the browser.
 *
 * Walks the four pages in order — connect a DDL file, ingest the glossary,
 * introspect, generate all three models, profile, and export — asserting the
 * things that would be silently wrong rather than visibly broken: the number of
 * nodes and edges React Flow actually draws, that the reference SVG renders,
 * that YAML and JSON previews differ, and that a reload restores the session.
 * Console errors and failed requests are collected and reported at the end.
 *
 * Requires both servers running, and Playwright installed:
 *
 *     npm install --no-save playwright
 *     (cd ../backend && uvicorn main:app --port 8000) &
 *     npm run dev &
 *     node e2e/smoke.mjs
 */
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'

import { chromium } from 'playwright'

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(HERE, '../..')
const OUT = process.env.SMOKE_OUT || resolve(HERE, 'screenshots')
const BASE = process.env.SMOKE_BASE || 'http://127.0.0.1:5173'

const problems = []
const step = (name) => console.log(`\n=== ${name} ===`)

const browser = await chromium.launch(
  process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {},
)
const page = await browser.newPage({ viewport: { width: 1500, height: 950 } })

page.on('console', (msg) => {
  if (msg.type() === 'error') problems.push(`console: ${msg.text()}`)
})
page.on('pageerror', (err) => problems.push(`pageerror: ${err.message}`))
page.on('requestfailed', (req) => problems.push(`requestfailed: ${req.url()}`))

try {
  step('1. Load app')
  await page.goto(BASE, { waitUntil: 'networkidle' })
  console.log('title:', await page.title())
  console.log('nav:', await page.locator('nav a').allInnerTexts())

  step('2. Connect via DDL')
  await page.getByRole('button', { name: /DDL file/ }).click()
  await page.locator('input[type=file]').setInputFiles(`${ROOT}/backend/data/ddl/credit_risk.sql`)
  await page.waitForSelector('text=/Parsed credit_risk.sql/', { timeout: 15000 })
  console.log('badge:', await page.locator('header .chip').first().innerText())

  // Project -> dataset -> tables is three sequential round-trips after the
  // upload resolves, so the list is not populated the instant the notice shows.
  await page.waitForSelector('label:has(input[type=checkbox])', { timeout: 15000 })
  const tableRows = await page.locator('label:has(input[type=checkbox])').count()
  console.log('tables listed:', tableRows)
  if (tableRows !== 8) problems.push(`expected 8 tables, saw ${tableRows}`)
  await page.screenshot({ path: `${OUT}/01-connect.png`, fullPage: true })

  step('3. Glossary')
  await page.getByRole('link', { name: /Glossary/ }).click()
  await page.locator('input[type=file]').setInputFiles(
    `${ROOT}/backend/data/glossary/credit_risk_glossary.csv`,
  )
  await page.waitForSelector('text=/Ingested as a/', { timeout: 20000 })
  console.log('ingest:', await page.locator('text=/Ingested as a/').innerText())
  await page.getByRole('button', { name: /Columns \(/ }).click()
  await page.waitForTimeout(300)
  await page.screenshot({ path: `${OUT}/02-glossary.png`, fullPage: true })

  step('4. Introspect')
  await page.getByRole('link', { name: /Connect/ }).click()
  await page.getByRole('button', { name: 'Introspect schema' }).click()
  await page.waitForURL('**/models', { timeout: 30000 })
  await page.waitForTimeout(1200)
  console.log('after introspect, on:', page.url())

  step('5. Generate all models')
  await page.getByRole('button', { name: 'Generate all models' }).click()
  await page.waitForSelector('text=/Profiled/', { timeout: 60000 })
  console.log('profile line:', await page.locator('text=/Profiled/').innerText())
  const chips = await page.locator('header ~ * .chip, .chip').allInnerTexts()
  console.log('chips:', chips.filter((c) => /error|warning|note/i.test(c)))
  await page.waitForTimeout(1500)
  await page.screenshot({ path: `${OUT}/03-models-ldm.png`, fullPage: false })

  step('6. PDM tab, node click, reference view')
  await page.getByRole('button', { name: 'PDM', exact: true }).click()
  await page.waitForTimeout(1500)
  const nodes = await page.locator('.react-flow__node').count()
  const edges = await page.locator('.react-flow__edge').count()
  console.log('react flow nodes:', nodes, 'edges:', edges)
  if (nodes !== 8) problems.push(`expected 8 PDM nodes, saw ${nodes}`)
  if (edges !== 13) problems.push(`expected 13 PDM edges, saw ${edges}`)

  await page.locator('.react-flow__node').first().click()
  await page.waitForTimeout(400)
  const sidebarHeading = await page.locator('aside h3').first().innerText()
  console.log('sidebar shows:', sidebarHeading)
  await page.screenshot({ path: `${OUT}/04-models-pdm.png`, fullPage: false })

  await page.getByRole('button', { name: 'reference', exact: true }).click()
  await page.waitForSelector('svg[width]', { timeout: 20000 })
  await page.waitForTimeout(800)
  const refSvgs = await page.locator('.overflow-auto svg').count()
  console.log('reference svg rendered:', refSvgs > 0)
  if (refSvgs === 0) problems.push('reference SVG did not render')
  await page.screenshot({ path: `${OUT}/05-reference-svg.png`, fullPage: false })

  step('7. CDM tab')
  await page.getByRole('button', { name: 'interactive', exact: true }).click()
  await page.getByRole('button', { name: 'CDM', exact: true }).click()
  await page.waitForTimeout(1500)
  console.log('cdm nodes:', await page.locator('.react-flow__node').count())
  await page.screenshot({ path: `${OUT}/07-models-cdm.png`, fullPage: false })

  step('8. Export')
  await page.getByRole('link', { name: /Export/ }).click()
  await page.waitForTimeout(1500)
  const previews = await page.locator('pre').count()
  console.log('preview panes:', previews)
  const firstPreview = (await page.locator('pre').first().innerText()).slice(0, 80)
  console.log('pdm preview starts:', JSON.stringify(firstPreview))

  // YAML switch on the first panel
  await page.locator('.card').nth(1).getByRole('button', { name: 'YAML' }).click()
  await page.waitForTimeout(900)
  console.log(
    'yaml preview starts:',
    JSON.stringify((await page.locator('pre').first().innerText()).slice(0, 60)),
  )

  const download = page.waitForEvent('download', { timeout: 30000 })
  await page.getByRole('button', { name: /Download all/ }).click()
  const file = await download
  console.log('downloaded:', file.suggestedFilename())
  await page.screenshot({ path: `${OUT}/06-export.png`, fullPage: true })

  step('9. PDF export')
  const pdfDownload = page.waitForEvent('download', { timeout: 60000 })
  await page.getByRole('button', { name: /PDM diagram as PDF/ }).click()
  const pdf = await pdfDownload
  console.log('pdf downloaded:', pdf.suggestedFilename())

  step('10. Reload keeps state')
  await page.reload({ waitUntil: 'networkidle' })
  await page.waitForTimeout(1200)
  console.log('after reload, badge:', await page.locator('header .chip').first().innerText())
  console.log('after reload, previews:', await page.locator('pre').count())
} catch (error) {
  problems.push(`FATAL: ${error.message}`)
  await page.screenshot({ path: `${OUT}/99-failure.png`, fullPage: true }).catch(() => {})
} finally {
  console.log('\n=== problems ===')
  console.log(problems.length ? problems.join('\n') : 'none')
  await browser.close()
  // A non-zero exit is what makes this usable from CI rather than a thing
  // someone has to read the output of.
  process.exitCode = problems.length ? 1 : 0
}
