import { expect, test, type Page } from '@playwright/test'
import type { ViteDevServer } from 'vite'
import type { CadEntity, Drawing } from '../src/types/cad'

let server: ViteDevServer
let origin: string

// 在临时 Vite 页面中挂载真实预览组件，所有 API 均由测试拦截，不使用项目账号或客户图纸。
test.beforeAll(async ({}, info) => {
  const { createServer } = await import('vite')
  server = await createServer({
    cacheDir: info.outputPath('vite'),
    server: { host: '127.0.0.1', port: 0, strictPort: false, hmr: false, ws: false },
    plugins: [{
      name: 'cad-preview-test',
      /** 只为测试入口提供虚拟模块。 */
      resolveId(id) { if (id === '/preview-test.js') return id },
      /** 复用项目的 Vue、Pinia 和组件样式。 */
      load(id) {
        if (id === '/preview-test.js') return `
          import { createApp } from 'vue'
          import { createPinia } from 'pinia'
          import Preview from '/src/components/CadPreview.vue'
          import '/src/styles/base.css'
          const app = createApp(Preview, { projectId: 'sample', fileId: 'sample', filename: 'sample.dwg', main: true, writable: false })
          app.use(createPinia()).mount('#mount')
          document.querySelector('#close').onclick = () => app.unmount()
        `
      },
    }],
  })
  await server.listen()
  const address = server.httpServer!.address()
  if (!address || typeof address === 'string') throw new Error('Missing test server address.')
  origin = 'http://127.0.0.1:' + address.port
})

test.afterAll(async () => { await server?.close() })

/** 中线穿过有孔填充，测试逆序命中、填充孔洞和隐藏图层。 */
function sample(count: number): Drawing {
  const pen = { color: '#009966', linetype: 'Continuous', weight_mm: 0.25 }
  const layers = ['线条', '填充'].map(name => ({ name, ...pen, off: false, frozen: false, locked: false }))
  const line: CadEntity = {
    id: 'axis', handle: 'axis', kind: 'LINE', layer: '线条', style_id: 0, text: null, height: null, angle: 0,
    path: 'M0,50L100,50', bounds: { min: [0, 50], max: [100, 50] },
  }
  const entities = Array.from({ length: count - 2 }, (_, i): CadEntity => ({
    ...line, id: 'line-' + i, handle: String(i), path: 'M0,0L100,0', bounds: { min: [0, 0], max: [100, 0] },
  }))
  entities.push(line, {
    ...line, id: 'ring', handle: 'ring', kind: 'HATCH', layer: '填充', style_id: 1,
    path: 'M0,0H100V100H0ZM30,30H70V70H30Z', bounds: { min: [0, 0], max: [100, 100] },
  })
  return {
    report: {
      source_id: 'sample', source_sha256: null, source_unit: 'mm', dwg_version: 'AC1032',
      bounds_source: entities.at(-1)!.bounds, objects: [], omitted_counts: {}, layers: [], layouts: [],
      dependencies: [], unsupported_objects: [], entity_counts: {}, rendered_counts: {}, ignored_counts: {},
      failed_counts: {}, approximate_counts: {}, issues: [],
    },
    layers, entities, styles: layers.map(l => ({ ...pen, layers: [l.name], dashes: [], labels: [], font: null })),
    patterns: {}, gradients: {}, line_marks: {}, glyphs: [], font_dependencies: [], runs: {}, font_usage: {}, substitutions: {},
  }
}

/** 只放行前端静态资源，后端请求始终使用合成图纸。 */
async function openPreview(page: Page, count: number) {
  await page.route(origin + '/', route => route.fulfill({
    contentType: 'text/html; charset=utf-8',
    body: '<button id="close">关闭预览</button><div id="mount" style="display:flex;flex-direction:column;width:800px;height:600px"></div>'
      + '<script type="module" src="/preview-test.js"></script>',
  }))
  await page.route(origin + '/api/**', route => route.fulfill({ json: { succeed: true, data: sample(count) } }))
  await page.goto(origin)
  const svg = page.getByLabel('模型空间底图')
  await expect(svg).toBeVisible()
  return svg
}

test('大图限制节点数，穿孔拾取、关层和快速缩放平移仍可用', async ({ page }) => {
  const svg = await openPreview(page, 10001)
  const base = page.locator('canvas').first()
  await expect(base).toHaveAttribute('data-rendered', '10001')
  await expect(svg.locator('[data-entity]')).toHaveCount(0)
  // 检查实际像素，避免空白画布也能依赖几何命中通过交互测试。
  expect(await base.evaluate((node: HTMLCanvasElement) => {
    const ctx = node.getContext('2d')!
    const x = node.width / 2
    const y = node.height / 2
    return [ctx.getImageData(x, y - 40, 1, 1).data[3], ctx.getImageData(x, y - 150, 1, 1).data[3]]
  })).toEqual([0, 255])
  const box = (await svg.boundingBox())!
  const x = box.x + box.width / 2
  const y = box.y + box.height / 2
  await page.mouse.click(x, y)
  await expect(page.locator('.cad-info')).toContainText('#axis')
  await page.mouse.click(x + 155, y)
  await expect(page.locator('.cad-info')).toContainText('#ring')
  await page.getByTitle('图层与样式').click()
  await page.getByLabel('显示图层 填充').uncheck()
  await expect(base).toHaveAttribute('data-rendered', '10000')
  await expect(page.locator('.cad-info')).not.toContainText('#ring')
  await page.getByLabel('关闭面板').click()
  const initial = await svg.getAttribute('viewBox')
  await page.getByTitle('放大', { exact: true }).click()
  await expect(svg).not.toHaveAttribute('viewBox', initial!)
  const zoomed = await svg.getAttribute('viewBox')
  await page.mouse.move(x, y)
  await page.mouse.down()
  await page.mouse.move(x + 60, y + 25, { steps: 10 })
  await page.mouse.up()
  await expect(svg).not.toHaveAttribute('viewBox', zoomed!)
  await expect.poll(() => base.evaluate(c => (c as HTMLCanvasElement).style.transform)).toBe('')
  await page.getByTitle('适应窗口').click()
  await page.locator('#close').click()
  await expect(page.locator('canvas')).toHaveCount(0)
})

test('阈值以内保留逐图元 SVG，缺少 Path2D 时回退', async ({ page }) => {
  const svg = await openPreview(page, 10000)
  await expect(svg.locator('[data-entity]')).toHaveCount(10000)
  await page.unrouteAll()
  await page.addInitScript(() => { Object.defineProperty(window, 'Path2D', { value: undefined }) })
  await openPreview(page, 10001)
  await expect(svg.locator('[data-entity]')).toHaveCount(10001)
})

test('浏览器无法分配画布时回退到 SVG', async ({ page }) => {
  await page.addInitScript(() => { Object.defineProperty(HTMLCanvasElement.prototype, 'getContext', { value: () => null }) })
  const svg = await openPreview(page, 10001)
  await expect(svg.locator('[data-entity]')).toHaveCount(10001)
  await expect(page.locator('canvas')).toHaveCount(0)
})
