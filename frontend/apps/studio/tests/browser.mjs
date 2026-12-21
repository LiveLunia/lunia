import { chromium } from 'playwright-core'
import assert from 'node:assert/strict'
const browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL || 'chrome', headless: true })
const errors = []
const base = process.env.STUDIO_URL || 'http://127.0.0.1:5173/studio/'
async function setup(width = 1920, height = 1080) {
  const page = await browser.newPage({ viewport: { width, height }, reducedMotion: 'reduce' })
  page.setDefaultTimeout(4000)
  page.on('pageerror', (e) => {
    console.error(e.message)
    errors.push(e.message)
  })
  page.on('console', (m) => {
    if (m.type() === 'error' || m.type() === 'warning') {
      console.log(m.text().slice(0, 260))
      errors.push(m.text().slice(0, 128))
    }
  })
  await page.goto(base)
  await page.locator('.vue-flow__edge').first().waitFor()
  await page.evaluate(() => document.fonts.ready)
  // Wait for the initial fit to expose the rightmost node before sampling sockets.
  await page.waitForFunction(() => {
    const reply = document.querySelector('.vue-flow__node[data-id="reply"]')
    return reply && reply.getBoundingClientRect().right < innerWidth - 65
  })
  await page.waitForTimeout(180)
  return page
}
const point = async (locator) => {
  const b = await locator.boundingBox()
  assert.ok(b, 'No box for ' + locator)
  return [b.x + b.width / 2, b.y + b.height / 2]
}
const args = process.argv.slice(2)
async function check(name, fn) {
  if (args.length && !args.includes(name)) return
  const page = await setup()
  const el = (s) => page.locator(s),
    button = (name) => page.getByRole('button', { name, exact: true }).first()
  const press = (k) => page.keyboard.press(k)
  async function count(s, n) {
    await page
      .waitForFunction(([s, n]) => document.querySelectorAll(s).length === n, [s, n], { timeout: 2500 })
      .catch(async () => assert.equal(await el(s).count(), n, s))
  }
  const drag = async (a, b, button = 'left', steps = 12) => {
    await page.mouse.move(...a)
    await page.mouse.down({ button })
    await page.mouse.move(...b, { steps })
    await page.mouse.up({ button })
    await page.waitForTimeout(150)
  }
  try {
    await fn(page, el, button, press, count, drag)
    console.log('PASS', name)
  } catch (e) {
    console.error(
      'FAIL',
      name,
      e.message.slice(0, 900),
      e.stack
        .split('\n')
        .filter((t) => t.includes('browser.mjs'))
        .slice(0, 3),
    )
    await page.screenshot({ path: '.test-results/' + name + '-error.png' })
    errors.push(name)
  } finally {
    await page.close()
  }
}
function sameCurve(before, after) {
  const read = (path) =>
    path
      .split(/[MC ]+/)
      .filter(Boolean)
      .map(Number)
  const now = read(after),
    original = read(before)
  assert.equal(now.length, original.length)
  assert.ok(
    now.every((v, i) => Math.abs(v - original[i]) < 0.02),
    JSON.stringify({ now, original }),
  )
}
const ns = '.vue-flow__node',
  es = '.vue-flow__edge'
const by = (id) => ns + '[data-id="' + id + '"]'
const handle = (id, h) => by(id) + ' [data-handleid="' + h + '"]'
try {
  await check('keyboard', async (p, $, btn, key, count) => {
    await count(ns, 10)
    await p.mouse.move(1690, 800)
    await key('Shift+a')
    await $('.searchbox input').fill('focus')
    await key('Enter')
    await count('.ghost', 1)
    await count(ns, 10)
    await p.mouse.click(1670, 728)
    await count(ns, 11)
    await key('F2')
    await $('.node header input').fill('当前关注')
    await key('Enter')
    await count('.node header input', 0)
    await p.getByText('当前关注').waitFor()
    await key('Control+z')
    await key('Control+z')
    await count(ns, 10)
    await key('Control+Shift+z')
    await count(ns, 11)
    await key('Delete')
    await count(ns, 10)
    await key('n')
    await count('.family', 12)
    const h = await $('.pie').evaluate((e) => [
      e.scrollHeight,
      e.clientHeight,
      e.getBoundingClientRect().bottom,
    ])
    assert.ok(h[0] <= h[1] + 1 && h[2] < 1080, JSON.stringify(h))
    await key('Escape')
    await count('.pie', 0)
    await key('q')
    await $('.ring button').first().click()
    await btn('返回').click()
    await key('Escape')
    await key('Control+k')
    await $('.searchbox input').fill('全选')
    await key('Enter')
    await count(ns + '.selected', 10)
    await key('Alt+a')
    await count(ns + '.selected', 0)
    await $(by('feel') + ' header strong').click()
    await key('Shift+ArrowRight')
    assert.ok((await $(ns + '.selected').count()) > 2)
    await key('Control+g')
    await count(ns, 5)
    await key('Tab')
    await count(ns, 6)
    await key('Tab')
    await count(ns, 5)
    await key('Control+Alt+g')
    await count(ns, 10)
    await count(es, 13)
    await key('Control+s')
    await p.reload()
    await count(ns, 10)
  })
  await check('canvas', async (p, $, btn, key, count, drag) => {
    const chat = $(by('chat')),
      title = chat.locator('header strong')
    const [x, y] = await point(title)
    await drag([x, y], [x + 42, y - 58])
    const after = await point(title)
    assert.ok(after[0] - x > 35, 'drag')
    await key('Control+z')
    await p.waitForTimeout(80)
    assert.ok(Math.abs((await point(title))[0] - x) < 3, 'undo drag')
    await p.keyboard.down('Alt')
    await drag([400, 970], [515, 922])
    await p.keyboard.up('Alt')
    assert.ok((await point(title))[0] > x + 100, 'pan')
    await key('Shift+f')
    await p.waitForTimeout(150)
    const b = await chat.boundingBox()
    await drag([b.x - 15, b.y - 18], [b.x + b.width + 10, b.y + b.height + 8])
    await count(ns + '.selected', 1)
    await key('b')
    await p.mouse.click(b.x + b.width + 10, b.y + 20)
    await p.mouse.move(b.x + 20, b.y + 40)
    await count('.selection-layer', 1)
    await p.mouse.click(b.x + 20, b.y + 40)
    await count(ns + '.selected', 1)
    await key('g')
    await key('x')
    await p.mouse.move(b.x + 55, b.y + 100)
    await p.mouse.click(b.x + 55, b.y + 100)
    assert.ok(Math.abs((await chat.boundingBox()).y - b.y) < 3)
    await key('h')
    await count('.node.folded', 1)
    await key('h')
    await key('F9')
    await key('F5')
    await count('.trace', 1)
    await btn('继续').waitFor()
    await key('F10')
    await key('Shift+F5')
  })
  await check('connections', async (p, $, btn, key, count, drag) => {
    const src = await point($(handle('llm', 'o1')))
    await drag(src, [1710, 824])
    await $('.searchbox input').waitFor()
    await $('.searchbox input').fill('工具模型')
    await key('Enter')
    await count('.placement-link', 1)
    await count(es, 13)
    await p.mouse.move(1650, 810)
    await p.mouse.wheel(0, -175)
    await p.waitForTimeout(320)
    await drag([1650, 810], [1530, 730], 'middle')
    await p.mouse.move(1650, 810)
    await p.waitForFunction(
      () => {
        const pin = document.querySelector('.ghost .vue-flow__handle-left')?.getBoundingClientRect()
        return pin && Math.hypot(pin.x + pin.width / 2 - 1650, pin.y + pin.height / 2 - 810) < 1
      },
      undefined,
      { timeout: 500 },
    )
    const preview = await $('.placement-link path').last().getAttribute('d')
    await p.mouse.click(1650, 810)
    await count(ns, 11)
    await count(es, 14)
    sameCurve(preview, await $('.vue-flow__edge.new .vue-flow__edge-path').getAttribute('d'))
    await key('Control+z')
    await count(ns, 10)
    await key('Shift+f')
    await p.waitForTimeout(120)
    const h = await point($(handle('feel', 'o2'))),
      dst = await point($(handle('reply', 'i0')))
    await drag(h, dst)
    await count(es, 13)
    const path = () => $('.vue-flow__edge-path').first()
    await key('Control+z')
    await count(es, 13)
    const coord = await path().evaluate((path) => {
      const pt = path.getPointAtLength(path.getTotalLength() / 2).matrixTransform(path.getScreenCTM())
      return [pt.x, pt.y]
    })
    const [x, y] = coord
    await p.keyboard.down('Shift')
    await drag([x, y - 32], [x, y + 32], 'right')
    await p.keyboard.up('Shift')
    await count('.reroute', 1)
    await count(es, 14)
    await key('Control+z')
    await count(es, 13)
    await p.keyboard.down('Control')
    await drag([x, y - 32], [x, y + 32], 'right')
    await p.keyboard.up('Control')
    await count(es, 12)
  })
  await check('plugins', async (p, $, btn, key, count) => {
    await btn('插件管理').click()
    await $('.diagnosis .amber').waitFor()
    await $('.rule select').nth(7).selectOption({ label: '独占' })
    await $('.rule select').nth(5).selectOption({ label: '独占' })
    await count('.diagnosis .amber', 0)
    await btn('热重载').click()
    await p.getByText(/运行版本 v2/).waitFor()
    await btn('派发测试事件').click()
    await count('.task-list>div', 1)
    await btn('派发测试事件').click()
    await count('.task-list>div', 2)
    await btn('回退上一版').click()
    await p.getByText(/运行版本 v3/).waitFor()
    await key('Escape')
    await count('.plugins', 0)
    await $('.file').click()
    await btn('表情包管理器').click()
    await count(ns, 6)
    await $(by('sticker') + ' header strong').click()
    await key('Tab')
    await count(ns, 4)
    await key('Tab')
    await count(ns, 6)
  })
  await check('lab', async (p, $, btn, key, count) => {
    await btn('Lab').click()
    const part = $('[data-part=s]'),
      target = $('[data-depth=d2] .depth-head')
    const before = await $('.assembled').innerText()
    await part.locator('svg').first().dragTo(target)
    await count('[data-depth=d2] [data-part=s]', 1)
    assert.notEqual(await $('.assembled').innerText(), before)
    await part.locator('textarea').fill('测试编辑')
    await key('Shift+a')
    await count('.searchbox', 0)
    await p.getByText('测试编辑A').first().waitFor()
    await btn('运行对比').click()
    await btn('运行对比').waitFor()
    await btn('匿名盲测').click()
    assert.ok(!(await $('body').innerText()).includes('DeepSeek'))
    await btn('更喜欢 A').click()
    assert.ok((await $('.blind').innerText()).includes('DeepSeek'))
    await btn('下一组').click()
    await btn('结束盲测').click()
    await btn('Graph Editor').click()
    await count(ns, 10)
  })
  await check('benchmark', async (p, $, btn, key, count) => {
    await btn('Benchmark').click()
    await count('.plot', 4)
    await $('.filters button').first().click()
    await count('.analysis tbody tr', 2)
    await p.getByLabel('分析指标').selectOption('latency')
    await p.getByLabel('场景').selectOption('日常陪伴')
    await $('.mark').first().hover()
    await count('.chart-tip', 1)
    await $('.mark').first().click()
    await count('.detail', 1)
    await key('Escape')
    await btn('运行记录').click()
    await p.getByLabel('状态', { exact: true }).selectOption('超时')
    await $('.runs tbody tr').first().click()
    await count('.detail', 1)
    await key('Escape')
    await btn('实验配置').click()
    await btn('载入 Lab A / B').click()
    await $('.config input').nth(2).fill('0.01')
    await btn('开始批量实验').click()
    await btn('断点续接').waitFor()
    await $('.run-bar input').fill('3')
    await btn('断点续接').click()
    await btn('暂停').click()
    const at = await $('.run-bar h2').textContent()
    await p.reload()
    await btn('Benchmark').click()
    assert.equal(at, await $('.run-bar h2').textContent())
    await btn('继续').click()
    await btn('取消').click()
    await btn('断点续接').click()
    await btn('暂停').click()
    await btn('取消').click()
    await p.getByLabel('实验历史').selectOption('0')
    await count('.analysis tbody tr', 3)
  })
  await check('new', async (p, $, btn, key, count) => {
    await $('.file').click()
    await $('.menu-body button').last().click()
    await p.getByLabel('工作流名称').fill('新实验')
    await btn('创建').click()
    await count(ns, 0)
    await p.mouse.move(800, 480)
    await key('n')
    await btn('消息事件').click()
    await count(ns, 0)
    await p.mouse.click(840, 420)
    await count(ns, 1)
    await key('Control+s')
    await btn('插件管理').click()
    await btn('保存为插件').click()
    const download = p.waitForEvent('download')
    await btn('导出 Graph').click()
    const path = await (await download).path()
    await key('Escape')
    await $('.file').click()
    await $('.menu-body button').last().click()
    await $('input[type=file]').setInputFiles(path)
    await p.getByText('1 个节点，0 条连线').waitFor()
    await btn('创建').click()
    await count(ns, 1)
    await p.reload()
    await $('.file').click()
    await btn('新实验 副本').click()
    await count(ns, 1)
  })
  await check('actor', async (p, $, btn, key, count) => {
    await btn('Lab').click()
    await btn('角色观察').click()
    await count('.beat', 7)
    const original = await $('.state').innerText()
    await $('.beat').nth(1).click()
    assert.notEqual(await $('.state').innerText(), original)
    await btn('能力沙盒').click()
    await btn('模拟提交行为').click()
    await btn('模拟失败').click()
    await p.getByText(/发送失败，不记录/).waitFor()
    await p.getByLabel('自然语言意图').fill('帮我查天气')
    await p.getByText('未匹配', { exact: true }).waitFor()
    await count('.asset', 0)
  })
  await check('placement', async (p, $, btn, key, count, drag) => {
    const undo = $('[title="撤销"]')
    const fresh = async () => {
      await count(ns, 10)
      await count(es, 13)
      assert.ok(await undo.isDisabled())
      await btn('保存').waitFor()
    }
    await p.mouse.move(810, 600)
    await key('n')
    await btn('消息事件').click()
    await count('.ghost', 1)
    await fresh()
    await p.mouse.move(1070, 320)
    await key('Escape')
    await count('.ghost', 0)
    await fresh()
    const search = async () => {
      await key('Shift+a')
      await $('.searchbox input').fill('focus')
      await key('Enter')
      await count('.ghost', 1)
    }
    await search()
    await p.mouse.click(540, 515, { button: 'right' })
    await count('.ghost', 0)
    await count('.menu-body', 0)
    await fresh()
    await search()
    const start = await $('.ghost').boundingBox()
    await $('[title="缩小"]').click()
    await count('.ghost', 1)
    await $('.minimap').click()
    await count('.ghost', 1)
    await p.mouse.move(870, 602)
    await p.mouse.wheel(0, 205)
    await p.waitForTimeout(300)
    await p.keyboard.down('Alt')
    await drag([870, 602], [960, 652])
    await p.keyboard.up('Alt')
    await p.mouse.move(1170, 703)
    // Chrome can coalesce mousemove until the next frame. Read the painted title.
    await p.waitForFunction(
      () => {
        const head = document.querySelector('.ghost header')?.getBoundingClientRect()
        return (
          head && Math.abs(head.x + head.width / 2 - 1170) < 1 && Math.abs(head.y + head.height / 2 - 703) < 1
        )
      },
      undefined,
      { timeout: 500 },
    )
    const preview = await $('.ghost').boundingBox()
    assert.ok(preview.width < start.width)
    assert.ok(Math.abs(preview.x + preview.width / 2 - 1170) < 1)
    assert.ok(Math.abs(preview.y + (preview.width * 18.5) / 226 - 703) < 1)
    await fresh()
    await p.mouse.click(1170, 703)
    await count('.ghost', 0)
    await count(ns, 11)
    const placed = await $(ns + '.selected').boundingBox()
    assert.ok(Math.hypot(placed.x - preview.x, placed.y - preview.y) < 1)
    await key('Control+z')
    await count(ns, 10)
    await search()
    await key('Escape')
    await key('Control+Shift+z')
    await count(ns, 11)
    await key('Control+z')
    await count(ns, 10)
    await key('Shift+f')
    await p.waitForTimeout(120)
    const old = await $(es).evaluateAll((els) => els.map((e) => e.dataset.id))
    for (const cancel of [true, false]) {
      await drag(await point($(handle('reply', 'i0'))), [1420, 817])
      await $('.searchbox input').fill('文本常量')
      await key('Enter')
      await count('.placement-link', 1)
      const path = $('.placement-link path').last()
      const first = await path.getAttribute('d')
      await p.mouse.move(1180, 793)
      await p.waitForTimeout(40)
      const preview = await path.getAttribute('d')
      assert.notEqual(first, preview)
      assert.deepEqual(await $(es).evaluateAll((els) => els.map((e) => e.dataset.id)), old)
      await p.mouse.click(1180, 793, { button: cancel ? 'right' : 'left' })
      await count('.placement-link', 0)
      await count(ns, cancel ? 10 : 11)
      await count(es, 13)
      if (!cancel) {
        await count(es + '[aria-label="Edge from llm to reply"]', 0)
        sameCurve(preview, await $('.vue-flow__edge.new .vue-flow__edge-path').getAttribute('d'))
        await key('Control+z')
        await count(ns, 10)
      }
      assert.deepEqual(await $(es).evaluateAll((els) => els.map((e) => e.dataset.id)), old)
    }
  })
  await check('wire-motion', async (p, $, btn, key, count, drag) => {
    await p.emulateMedia({ reducedMotion: 'no-preference' })
    const link = (a, b) => $(es + '[aria-label="Edge from ' + a + ' to ' + b + '"] .vue-flow__edge-path')
    const edge = link('chat', 'feel')
    const fixed = await edge.getAttribute('d')
    const restored = async () => sameCurve(fixed, await edge.getAttribute('d'))
    const head = (id) => $(by(id) + ' header strong')
    await key('Shift+a')
    await $('.searchbox input').fill('文本替换')
    await key('Enter')
    await p.mouse.click(240, 840)
    await count(ns, 11)
    const loose = $(ns + '.selected header strong')
    const mid = await edge.evaluate((path) => {
      const pos = path.getPointAtLength(path.getTotalLength() / 2).matrixTransform(path.getScreenCTM())
      return [pos.x, pos.y]
    })
    await drag(await point(loose), [mid[0], mid[1] - 52])
    await count(es, 13)
    await restored()
    await drag(await point(loose), mid)
    await count(es, 14)
    await key('Control+z')
    await key('Control+z')
    await key('Control+z')
    await count(ns, 10)
    await restored()
    const beforeOverlap = await edge.getAttribute('d')
    await drag(await point(head('reply')), [376, 400])
    assert.equal(await edge.getAttribute('d'), beforeOverlap)
    await key('Control+z')
    await p.mouse.move(...(await point(head('feel'))))
    await p.mouse.down()
    for (const [x, y] of [
      [380, 412],
      [206, 380],
      [173, 579],
      [143, 586],
      [161, 280],
      [380, 340],
      [422, 490],
      [605, 450],
    ]) {
      await p.mouse.move(x, y, { steps: 9 })
      await p.waitForTimeout(25)
      assert.match(await edge.getAttribute('d'), /^M[^A-Z]+C[^A-Z]+(C[^A-Z]+)?$/)
    }
    await p.mouse.up()
    await key('Control+z')
    await count(es, 13)
    await restored()
    const [tx, ty] = await point($(handle('reply', 'i0')))
    await p.mouse.move(...(await point($(handle('feel', 'o2')))))
    await p.mouse.down()
    const [ix, iy] = await point($(handle('curve', 'i0')))
    await p.mouse.move(ix, iy, { steps: 8 })
    await p.getByText('端口不兼容', { exact: true }).waitFor()
    await p.mouse.move(tx - 17, ty, { steps: 18 })
    await p.getByText('松开替换连接', { exact: true }).waitFor()
    await count('.vue-flow__handle.valid', 1)
    await p.mouse.up()
    await link('feel', 'reply').waitFor()
    assert.match(await link('feel', 'reply').evaluate((el) => getComputedStyle(el).animationName), /join/)
    await key('Control+z')
    await btn('自动布局').click()
    await p.waitForTimeout(420)
    const memory = await $(by('memory')).boundingBox()
    const frame = await $('.frame').first().boundingBox()
    assert.ok(memory.y > frame.y + frame.height)
    await key('Control+z')
    await restored()
  })
  await check('semantics', async (p, $, btn, key, count) => {
    await p.evaluate(() => document.fonts.ready)
    const cdp = await p.context().newCDPSession(p)
    await cdp.send('DOM.enable')
    await cdp.send('CSS.enable')
    async function checkFont(selector, family) {
      const { root } = await cdp.send('DOM.getDocument')
      const { nodeId } = await cdp.send('DOM.querySelector', { nodeId: root.nodeId, selector })
      const { fonts } = await cdp.send('CSS.getPlatformFontsForNode', { nodeId })
      assert.ok(
        fonts.some(
          (f) =>
            f.isCustomFont &&
            (f.familyName.startsWith(family) || (f.postScriptName && f.postScriptName.startsWith(family))),
        ),
        selector + ' ' + JSON.stringify(fonts),
      )
    }
    await checkFont('.brand', 'Nunito')
    await checkFont('.node header strong', 'ChillRoundF')
    await checkFont('.jack span', 'ChillRoundM')
    await count('.brand img', 0)
    for (const dark of [false, true]) {
      if (dark) await $('.utilities button').nth(1).click()
      const pins = await $('.jack .vue-flow__handle').evaluateAll((els) =>
        els.map((el) => [
          el.title.split(' · ').at(-1),
          getComputedStyle(el).getPropertyValue('--port').trim(),
        ]),
      )
      const colors = new Map(pins)
      assert.ok([...colors.values()].every(Boolean))
      assert.equal(colors.size, new Set(colors.values()).size)
      assert.ok(pins.every(([type, color]) => colors.get(type) === color))
      await p.mouse.move(820, 540)
      await key('n')
      await count('.family', 12)
      const bands = await $('.family strong').evaluateAll((els) =>
        els.map((el) => getComputedStyle(el).backgroundColor),
      )
      assert.equal(new Set(bands).size, 12)
      await key('Escape')
    }
    await btn('Lab').click()
    await checkFont('.segment strong', 'Nunito')
    const inks = await $('.segment').evaluateAll((els) =>
      els.map((e) => [
        getComputedStyle(e).borderLeftColor,
        getComputedStyle(e.querySelector('strong')).color,
        getComputedStyle(e).borderLeftWidth,
      ]),
    )
    assert.ok(inks.every(([a, b, w]) => a === b && w === '2px'))
    assert.equal(new Set(inks.map((a) => a[0])).size, 6)
    await $('.depth[data-depth="d1"] article').hover()
    await count('.segment.traced', 1)
    assert.equal(
      await $('.segment.traced strong').evaluate((e) => getComputedStyle(e).color),
      await $('.depth[data-depth="d1"] .depth-head strong').evaluate((e) => getComputedStyle(e).color),
    )
    const fill = await $('.params input')
      .first()
      .evaluate((e) => [
        Number.parseFloat(e.style.getPropertyValue('--progress')),
        (Number(e.value) / Number(e.max)) * 100,
      ])
    assert.equal(fill[0], fill[1])
    await btn('Benchmark').click()
    await checkFont('.chart-body text', 'Nunito')
    await $('.filters button').nth(1).hover()
    await count('.charts[data-highlight="1"]', 1)
    await count('tbody tr.lit', 1)
    await $('.mark[data-group="2"]').first().hover()
    await count('.charts[data-highlight="2"]', 1)
    await count('.chart-tip', 1)
  })
  await check('large', async (p, $, btn, key, count, drag) => {
    await $('.file').click()
    await btn('长链路压力测试').click()
    await count(ns, 256)
    await count(es, 240)
    await p.waitForTimeout(400)
    const title = $(by(120) + ' header strong')
    await title.click()
    await key('f')
    await p.waitForTimeout(200)
    const before = await point(title)
    await p.evaluate(() => {
      window.framesForDrag = []
      let start = performance.now()
      function frame(t) {
        window.framesForDrag.push(t - start)
        start = t
        window.raf = requestAnimationFrame(frame)
      }
      window.raf = requestAnimationFrame(frame)
    })
    const begin = Date.now()
    await drag(before, [before[0] + 60, before[1] + 32], 'left', 18)
    const elapsed = Date.now() - begin
    const frames = await p.evaluate(() => {
      cancelAnimationFrame(window.raf)
      return window.framesForDrag.slice(1).sort((a, b) => a - b)
    })
    console.log(
      'frame intervals (ms) median/p95',
      frames[Math.floor(frames.length / 2)],
      frames[Math.floor(0.95 * frames.length)],
    )
    assert.ok((await point(title))[0] > before[0] + 40)
    const initial = await $('.zoom').innerText()
    await p.mouse.wheel(0, 200)
    await p.waitForTimeout(350)
    assert.notEqual(await $('.zoom').innerText(), initial)
    const out = await point($(handle('120', 'o0')))
    const target = await point($(handle('122', 'i0')))
    const old = await $(es).evaluateAll((els) => els.map((el) => el.dataset.id))
    await drag(out, target)
    await count(es, 240)
    assert.ok(
      await $(es).evaluateAll((els, old) => els.some((el) => !old.includes(el.dataset.id)), old),
      'replaced wire in large graph',
    )
    console.log('256 nodes, 240 edges, drag ms (18 steps + 150ms settle)', elapsed)
  })
  assert.deepEqual(errors, [])
} finally {
  await browser.close()
}
