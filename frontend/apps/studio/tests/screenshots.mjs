import { chromium } from 'playwright-core'
import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'
const browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL || 'chrome', headless: true })
const errors = []
const base = process.env.STUDIO_URL || 'http://127.0.0.1:5173'
await mkdir('screenshots', { recursive: true })
try {
  for (const width of [1920, 2560]) {
    const height = (width * 9) / 16
    const page = await browser.newPage({ viewport: { width, height } })
    page.setDefaultTimeout(5000)
    page.on('pageerror', (e) => errors.push(e.message))
    page.on('console', (m) => {
      if (['warning', 'error'].includes(m.type())) errors.push(m.text().slice(0, 150))
    })
    const $ = (s) => page.locator(s)
    const click = async (name) => page.getByRole('button', { name, exact: true }).first().click()
    async function shot(name, save = true, keepPointer = false) {
      if (!keepPointer) await page.mouse.move(1, 1)
      await page.waitForTimeout(320)
      const clipped = await page.evaluate(() =>
        [
          ...document.querySelectorAll(
            '.mast,.tools,footer,.lab-scroll,.analysis,.pie,.filters,.chart-body,.stage,.dialog',
          ),
        ]
          .filter((el) => el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1)
          .map((el) => [el.className, el.scrollWidth - el.clientWidth, el.scrollHeight - el.clientHeight]),
      )
      console.log(name, clipped.length ? clipped : 'fits')
      assert.deepEqual(clipped, [], name + ' overflow')
      if (save) await page.screenshot({ path: 'screenshots/' + name + '.png' })
    }
    await page.goto(base)
    await page.evaluate(() => document.fonts.ready)
    await $('.vue-flow__edge').first().waitFor()
    await page.waitForTimeout(380)
    const full = width === 1920
    for (const theme of ['paper', 'graphite']) {
      const main = full === (theme === 'paper')
      const suffix = '-' + theme + '-' + width
      if (theme === 'graphite') await $('.utilities button').nth(1).click()
      await click('Graph Editor')
      await shot('graph' + suffix)
      const nodes = await $('.vue-flow__node').evaluateAll((els) =>
        els.map((n) => n.getBoundingClientRect().toJSON()),
      )
      assert.equal(nodes.length, 10)
      assert.ok(
        nodes.every((n) => n.x >= 65 && n.y > 135 && n.right < width && n.bottom < height - 65),
        JSON.stringify(nodes),
      )
      if (main) {
        await page.mouse.move(width / 2, height / 2)
        await page.keyboard.press('n')
        await page.getByRole('button', { name: '文本生成', exact: true }).hover()
        await shot('pie' + suffix, true, true)
        await page.keyboard.press('Escape')
        await click('插件管理')
        await shot('plugins' + suffix, full)
        await page.keyboard.press('Escape')
        if (full) {
          const port = await $('.vue-flow__node[data-id="llm"] [data-handleid="o1"]').boundingBox()
          await page.mouse.move(port.x + port.width / 2, port.y + port.height / 2)
          await page.mouse.down()
          await page.mouse.move(1620, 740, { steps: 14 })
          await page.mouse.up()
          await $('.searchbox input').waitFor()
          await shot('compatible' + suffix, true, true)
          await $('.searchbox input').fill('工具模型')
          await page.keyboard.press('Enter')
          await page.mouse.move(1630, 774)
          await $('.placement-link').waitFor()
          await shot('placement' + suffix, true, true)
          await page.keyboard.press('Escape')
          const head = await $('.vue-flow__node[data-id="reply"] header strong').boundingBox()
          await page.mouse.move(head.x + 16, head.y + 8)
          await page.mouse.down()
          await page.mouse.move(1150, 825, { steps: 15 })
          await shot('reverse' + suffix, true, true)
          await page.mouse.up()
          await page.keyboard.press('Control+z')
          await page.waitForTimeout(240)
        }
      }
      await click('Lab')
      await click('提示词实验')
      await shot('lab' + suffix)
      if (theme === 'graphite' && full) {
        await $('.depth[data-depth="d1"] article').hover()
        await shot('lab-linked' + suffix, true, true)
      }
      if (main) {
        await click('角色观察')
        await shot('actor' + suffix, !full)
        await click('能力沙盒')
        await shot('capability' + suffix, full)
        await click('匿名盲测')
        await shot('blind' + suffix, full)
        await click('结束盲测')
      }
      await click('Benchmark')
      await click('结果分析')
      await shot('benchmark' + suffix)
      if (theme === 'graphite' && full) {
        await $('.mark[data-group="2"]').first().hover()
        await shot('benchmark-linked' + suffix, true, true)
      }
      if (main) {
        await click('运行记录')
        await $('.runs tbody tr').first().click()
        await shot('sample' + suffix, !full)
        await page.keyboard.press('Escape')
        await click('实验配置')
        await shot('plan' + suffix, full)
      }
    }
    await page.close()
  }
  assert.deepEqual(errors, [])
} finally {
  await browser.close()
}
