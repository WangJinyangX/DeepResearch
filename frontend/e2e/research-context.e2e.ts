import { expect, test, type Page } from '@playwright/test'
import { fixtureIssuer, fixtureAuthConfig, simulateIdentity } from './fixtures/identity'

async function workspace(page: Page, role = 'researcher') {
  await simulateIdentity(page)
  const token = Buffer.from(JSON.stringify({ sub:'researcher', iss:fixtureIssuer, exp:Math.floor(Date.now()/1000)+3600 })).toString('base64url')
  await page.addInitScript(value => sessionStorage.setItem('dr-token', value), 'e30.' + token + '.fixture')
  const data:Record<string,unknown> = {
    '/api/auth/config':fixtureAuthConfig(),
    '/api/workspaces':[{id:'first',name:'产品组',role},{id:'second',name:'架构组',role}],
    '/api/status':{mode:'enterprise',missing:[]},
    '/api/capabilities':{reasons:[],submit_research:true},
    '/api/usage':{scopes:[],processing:{internal_model_allowed:true,reranker_enabled:true}},
  }
  await page.route('**/api/**', route => route.fulfill({json:data[new URL(route.request().url()).pathname] ?? []}))
  await page.goto('/')
  await expect(page.getByLabel('研究主题')).toBeVisible()
}

for (const stage of ['intakes','runs']) {
  test('switching workspace discards delayed ' + stage, async ({ page }) => {
    await workspace(page)
    const posts:string[]=[]
    let resume!:()=>void
    const paused = new Promise<void>(resolve=>{resume=resolve})
    await page.route(/\/api\/research\/(intakes|runs)$/, async route => {
      const request = route.request()
      if(request.method()!=='POST')return route.fallback()
      const kind = request.url().split('/').pop()!
      posts.push(kind+'/'+request.headers()['x-workspace-id'])
      if(kind===stage)await paused
      return route.fulfill({json:kind==='intakes'?{required:false}:
        {id:'old',topic:'旧问题',thread_id:'old',status:'queued',validation:{},sources:[]}})
    })
    await page.getByLabel('资料范围').selectOption('public')
    await page.getByLabel('研究主题').fill('旧问题')
    await page.getByRole('button',{name:'开始研究',exact:true}).click()
    await expect.poll(()=>posts.at(-1)).toBe(stage+'/first')
    await page.getByLabel('切换工作空间').selectOption('second')
    await expect(page.getByLabel('资料范围')).toHaveValue('internal')
    await page.getByLabel('研究主题').fill('新空间的草稿')
    resume()
    await expect(page.getByRole('button',{name:'开始研究',exact:true})).toBeEnabled()
    expect(posts).toEqual(stage==='intakes'?['intakes/first']:['intakes/first','runs/first'])
    await expect(page.getByLabel('研究主题')).toHaveValue('新空间的草稿')
    await expect(page.locator('.workspace-name')).toHaveText('架构组')
  })
}

test('switching workspace discards delayed research memories', async ({ page }) => {
  await workspace(page)
  let resume!: () => void
  const paused = new Promise<void>(resolve => { resume = resolve })
  await page.route('**/api/memories', async route => {
    const id = route.request().headers()['x-workspace-id']
    if (id === 'first') await paused
    await route.fulfill({ json: [{ id, kind: 'semantic', content: id + ' summary', created_at: '2026-01-01T00:00:00Z' }] })
  })
  const open = page.getByRole('button', { name: '研究记忆', exact: true })
  const first = page.waitForRequest('**/api/memories')
  await open.click()
  expect((await first).headers()['x-workspace-id']).toBe('first')
  await page.getByLabel('切换工作空间').selectOption('second')
  await open.click()
  const summaries = page.locator('.memory-card p')
  await expect(summaries).toHaveText(['second summary'])
  const delayed = page.waitForResponse('**/api/memories')
  resume()
  await (await delayed).finished()
  await page.evaluate(() => new Promise<void>(done => requestAnimationFrame(() => requestAnimationFrame(() => done()))))
  await expect(summaries).toHaveText(['second summary'])
})

for (const endpoint of ['metrics', 'dead-letters']) {
  test('switching workspace discards delayed ' + endpoint, async ({ page }) => {
    await workspace(page, 'admin')
    let release!: () => void
    const paused = new Promise<void>(resolve => { release = resolve })
    await page.route(/\/api\/(metrics|workspaces\/[^/]+\/dead-letters)$/, async route => {
      const first = route.request().headers()['x-workspace-id'] === 'first'
      const path = new URL(route.request().url()).pathname
      if (first && path.endsWith('/' + endpoint)) await paused
      const json = path === '/api/metrics'
        ? { completed: first ? 11 : 22 }
        : [{ run_id: first ? 'a' : 'b', message: first ? '故障甲' : '故障乙', failed_at: '2026-01-01T00:00:00Z' }]
      await route.fulfill({ json })
    })
    const settings = page.getByRole('button', { name: '工作台设置', exact: true })
    const first = page.waitForRequest('**/' + endpoint)
    await settings.click()
    expect((await first).headers()['x-workspace-id']).toBe('first')
    await page.getByLabel('切换工作空间').selectOption('second')
    await settings.click()
    const completed = page.getByText('完成 / 资料不足').locator('..').locator('dd').first()
    const message = page.locator('.settings-card .debug-result p').first()
    await expect(completed).toHaveText('22 / 0')
    await expect(message).toHaveText('故障乙')
    const delayed = page.waitForResponse(response =>
      response.url().endsWith('/' + endpoint) && response.request().headers()['x-workspace-id'] === 'first')
    release()
    await (await delayed).finished()
    await page.evaluate(() => new Promise<void>(done => requestAnimationFrame(() => requestAnimationFrame(() => done()))))
    expect(await completed.textContent()).toBe('22 / 0')
    expect(await message.textContent()).toBe('故障乙')
  })
}

async function originalResearch(page: Page) {
  await workspace(page)
  const run = { id: 'supplement', thread_id: 'thread-a', topic: '补查', status: 'completed', sources: [],
    validation: { supplement: { merged: false } }, report: '补查未合并', related_run_id: 'original', usage: {} }
  const original = { ...run, id: 'original', topic: '空间甲原问题', report: '原报告', related_run_id: null, validation: {} }
  await page.route('**/api/threads?*', route => route.fulfill({
    json: route.request().headers()['x-workspace-id'] === 'first' ? [{ id: 'thread-a', title: '空间甲会话' }] : [],
  }))
  await page.route('**/api/threads/thread-a/runs?*', route => route.fulfill({ json: [run] }))
  await page.route('**/api/research/runs/*/events?*', route =>
    route.fulfill({ contentType: 'text/event-stream', body: 'event: close\n\n' }))
  await page.route('**/api/research/runs/supplement', route => route.fulfill({ json: run }))
  await page.route('**/api/research/runs/original', route => route.fulfill({ json: original }))
  await page.getByLabel('切换工作空间').selectOption('second')
  await page.getByLabel('切换工作空间').selectOption('first')
  await page.getByRole('button', { name: '空间甲会话' }).click()
  const open = page.getByRole('button', { name: '查看原研究' })
  await expect(open).toBeVisible()
  return open
}

test('switching workspace discards delayed navigation back to the original research', async ({ page }) => {
  const open = await originalResearch(page)
  await open.click()
  await expect(page.getByText('空间甲原问题')).toBeVisible()
  await page.getByRole('button', { name: '空间甲会话' }).click()
  await expect(open).toBeVisible()
  let release!: () => void
  const paused = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/threads/thread-a/runs?*', async route => {
    await paused
    await route.fallback()
  })
  const pending = page.waitForRequest('**/api/threads/thread-a/runs?*')
  await open.click()
  await pending
  await page.getByLabel('切换工作空间').selectOption('second')
  await page.getByLabel('研究主题').fill('空间乙新问题')
  const delayed = page.waitForResponse('**/api/threads/thread-a/runs?*')
  release()
  await (await delayed).finished()
  await page.evaluate(() => new Promise<void>(done => requestAnimationFrame(() => requestAnimationFrame(() => done()))))
  expect(await page.getByText('空间甲原问题').count()).toBe(0)
  await expect(page.getByLabel('研究主题')).toHaveValue('空间乙新问题')
})

for (const path of ['research/runs/original', 'threads?*', 'threads/thread-a/runs?*']) {
  test('switching workspace discards delayed navigation errors for ' + path, async ({ page }) => {
    const open = await originalResearch(page)
    const url = '**/api/' + path
    await page.route(url, route => route.fulfill({ status: 403, json: { message: '当前研究不可访问' } }), { times: 1 })
    await open.click()
    await expect(page.getByRole('alert')).toContainText('当前研究不可访问')
    await page.getByRole('button', { name: '空间甲会话' }).click()
    await expect(open).toBeVisible()

    let release!: () => void
    const paused = new Promise<void>(resolve => { release = resolve })
    await page.route(url, async route => {
      await paused
      await route.fulfill({ status: 404, json: { message: '旧空间研究不存在' } })
    }, { times: 1 })
    const pending = page.waitForRequest(url)
    await open.click()
    const request = await pending
    await page.getByLabel('切换工作空间').selectOption('second')
    await expect(page.locator('.workspace-name')).toHaveText('架构组')
    const delayed = page.waitForResponse(response => response.request() === request)
    release()
    await (await delayed).finished()
    await page.evaluate(() => new Promise<void>(done => requestAnimationFrame(() => requestAnimationFrame(() => done()))))
    expect(await page.getByRole('alert').count()).toBe(0)
  })
}

test('workspace is tab-local and IME confirmation does not submit', async ({page,context})=>{
  await workspace(page)
  const other = await context.newPage()
  await workspace(other)
  await other.getByLabel('切换工作空间').selectOption('second')
  const requests:string[]=[]
  await page.route('**/api/research/intakes', route=>{
    if(route.request().method()!=='POST')return route.fallback()
    requests.push(route.request().headers()['x-workspace-id'])
    return route.fulfill({json:{required:false}})
  })
  await page.route('**/api/research/runs',route=>{
    requests.push(route.request().headers()['x-workspace-id'])
    return route.fulfill({status:409,json:{message:'测试请求已记录'}})
  })
  await page.bringToFront()
  const input=page.getByLabel('研究主题')
  await input.fill('核对两份方案')
  await input.dispatchEvent('keydown',{key:'Enter',code:'Enter',isComposing:true,keyCode:229})
  await input.press('Shift+Enter')
  await expect(page.getByRole('button',{name:'开始研究',exact:true})).toBeEnabled()
  expect(requests).toEqual([])
  await input.press('Enter')
  await expect(page.getByText('测试请求已记录')).toBeVisible()
  expect(requests).toEqual(['first','first'])
})

test('research examples respect the selected scope at all three widths', async ({page})=>{
  await workspace(page)
  for(const width of [1440,768,390]){
    await page.setViewportSize({width,height:width===390?844:1000})
    await page.getByLabel('资料范围').selectOption('internal')
    await expect(page.getByRole('heading',{name:'开始一项深度研究'})).toBeVisible()
    await expect(page.getByRole('link',{name:'纸桥研究案例'})).toBeVisible()
    await expect(page.getByRole('button',{name:'开始研究',exact:true})).toBeInViewport()
    await expect(page.getByRole('button',{name:/对比两份方案/})).toBeInViewport()
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy()
    if(process.env.E2E_SCREENSHOT_DIR)await page.screenshot({path:`${process.env.E2E_SCREENSHOT_DIR}/home-${width}.png`,fullPage:true})
    await page.getByRole('button',{name:/对比两份方案/}).click()
    await expect(page.getByLabel('研究主题')).toHaveValue(/资料库中的两份方案/)
    await expect(page.getByLabel('资料范围')).toHaveValue('internal')
    await page.getByLabel('资料范围').selectOption('public')
    await page.getByRole('button',{name:/技术选型/}).click()
    await expect(page.getByLabel('研究主题')).toHaveValue(/PostgreSQL/)
    await expect(page.getByLabel('资料范围')).toHaveValue('public')
    await page.getByLabel('研究主题').fill('')
    await page.evaluate(()=>scrollTo(0,0))
  }
})

test('membership loss clears the previous draft and refreshes the selected workspace', async ({ page }) => {
  await workspace(page)
  await page.getByLabel('研究主题').fill('原空间草稿')
  await page.route('**/api/workspaces', route => route.fulfill({
    json: [{ id: 'second', name: '架构组', role: 'researcher' }],
  }))
  await page.route('**/api/threads?*', route => route.fulfill({
    json: [{ id: 'new', title: route.request().headers()['x-workspace-id'] + '研究' }],
  }))
  await page.getByRole('button', { name: '工作台设置' }).click()
  await expect(page.getByLabel('切换工作空间')).toHaveValue('second')
  await expect(page.getByRole('button', { name: 'second研究' })).toBeVisible()
  await expect(page.getByLabel('研究主题')).toHaveValue('')
})

test('a delayed delete cannot clear a new draft', async ({ page }) => {
  await workspace(page, 'admin')
  let release!: () => void
  const paused = new Promise<void>(resolve => { release = resolve })
  let deleted = false
  await page.route('**/api/threads?*', route => route.fulfill({
    json: deleted ? [] : [{ id: 'old', title: '旧会话' }],
  }))
  await page.route('**/api/threads/old', async route => {
    await paused
    deleted = true
    await route.fulfill({ json: {} })
  })
  await page.getByLabel('切换工作空间').selectOption('second')
  await page.getByRole('button', { name: '旧会话', exact: true }).click()
  page.once('dialog', dialog => dialog.accept())
  const pending = page.waitForRequest('**/api/threads/old')
  await page.getByRole('button', { name: '删除研究 旧会话' }).click()
  await pending
  await page.getByRole('button', { name: '新建研究' }).click()
  await page.getByLabel('研究主题').fill('待提交的新问题')
  release()
  await expect(page.getByRole('button', { name: '旧会话', exact: true })).toHaveCount(0)
  await expect(page.getByLabel('研究主题')).toHaveValue('待提交的新问题')
})

test('returning to a workspace ignores an older thread page', async ({ page }) => {
  await workspace(page)
  let release!: () => void
  const paused = new Promise<void>(resolve => { release = resolve })
  let requests = 0
  await page.route('**/api/threads?*', async route => {
    const index = ++requests
    const stale = index === 1
    if (stale) await paused
    await route.fulfill({ json: [{ id: 'item', title: stale ? '过时列表' : '当前列表' + index }] })
  })
  const pending = page.waitForRequest('**/api/threads?*')
  const selector = page.getByLabel('切换工作空间')
  await selector.selectOption('second')
  await pending
  await selector.selectOption('first')
  await expect(page.getByRole('button', { name: '当前列表2' })).toBeVisible()
  await selector.selectOption('second')
  await expect(page.getByRole('button', { name: '当前列表3' })).toBeVisible()
  const stale = page.waitForResponse('**/api/threads?*')
  release()
  await stale
  await page.evaluate(() => new Promise<void>(done => requestAnimationFrame(() => requestAnimationFrame(() => done()))))
  expect(await page.getByRole('button', { name: '当前列表3' }).count()).toBe(1)
})

test('a completed delete refreshes the revisited workspace without using an obsolete cursor', async ({ page }) => {
  await workspace(page, 'admin')
  let deleted = false
  let releaseDelete!: () => void, releaseList!: () => void
  const deleting = new Promise<void>(resolve => { releaseDelete = resolve })
  const listing = new Promise<void>(resolve => { releaseList = resolve })
  await page.route('**/api/threads?*', async route => {
    if (route.request().headers()['x-workspace-id'] === 'first') return route.fulfill({ json: [] })
    if (deleted) {
      await listing
      return route.fulfill({ json: [] })
    }
    await route.fulfill({ json: [{ id: 'old', title: '将删除的会话' }], headers: { 'X-Next-Cursor': 'stale' } })
  })
  await page.route('**/api/threads/old', async route => {
    await deleting
    deleted = true
    await route.fulfill({ json: {} })
  })
  const selector = page.getByLabel('切换工作空间')
  await selector.selectOption('second')
  const pending = page.waitForRequest('**/api/threads/old')
  page.once('dialog', dialog => dialog.accept())
  await page.getByRole('button', { name: '删除研究 将删除的会话' }).click()
  await pending
  await selector.selectOption('first')
  await selector.selectOption('second')
  await expect(page.getByRole('button', { name: '加载更多研究' })).toBeVisible()
  await page.getByLabel('研究主题').fill('新草稿')
  const refreshed = page.waitForRequest('**/api/threads?*')
  releaseDelete()
  expect(new URL((await refreshed).url()).searchParams.has('cursor')).toBe(false)
  await expect(page.getByRole('button', { name: '加载更多研究' })).toHaveCount(0)
  releaseList()
  await expect(page.getByRole('button', { name: '将删除的会话', exact: true })).toHaveCount(0)
  await expect(page.getByLabel('研究主题')).toHaveValue('新草稿')
})

async function startRename(page: Page) {
  await workspace(page)
  const threads = [{ id: 'a', title: '甲会话' }, { id: 'b', title: '乙会话' }]
  await page.route('**/api/threads?*', route => route.fulfill({ json: threads }))
  for (const { id, title } of threads) {
    const run = { id, thread_id: id, topic: title, status: 'completed', report: '报告', sources: [], validation: {}, usage: {} }
    await page.route('**/api/threads/' + id + '/runs?*', route => route.fulfill({ json: [run] }))
    await page.route('**/api/research/runs/' + id, route => route.fulfill({ json: run }))
  }
  await page.route('**/api/research/runs/*/events?*', route =>
    route.fulfill({ contentType: 'text/event-stream', body: 'event: close\n\n' }))
  await page.getByLabel('切换工作空间').selectOption('second')
  await page.getByRole('button', { name: '甲会话', exact: true }).click()
  await page.getByRole('button', { name: '重命名会话' }).click()
  await page.getByLabel('会话名称').fill('甲草稿')
  return threads
}

test('thread rename drafts never follow navigation or new research', async ({ page }) => {
  const threads = await startRename(page)
  const title = page.getByLabel('会话名称')
  const second = page.getByRole('button', { name: '乙会话', exact: true })
  await second.click()
  await expect(page.getByRole('button', { name: '重命名会话' })).toBeVisible()
  await expect(title).toHaveCount(0)
  await page.getByRole('button', { name: '重命名会话' }).click()
  await expect(title).toHaveValue('乙会话')
  await page.getByRole('button', { name: '新建研究' }).click()
  await second.click()
  await expect(page.getByRole('button', { name: '重命名会话' })).toBeVisible()
  await expect(title).toHaveCount(0)
  await page.route('**/api/threads/b', route => {
    threads[1].title = route.request().postDataJSON().title
    return route.fulfill({ json: threads[1] })
  })
  await page.getByRole('button', { name: '重命名会话' }).click()
  await title.fill('乙更新')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByRole('button', { name: '乙更新', exact: true })).toBeVisible()
  await expect(title).toHaveCount(0)
})

for (const status of [200, 409]) {
  test('delayed thread rename preserves a later edit after ' + status, async ({ page }) => {
    const threads = await startRename(page)
    let release!: () => void
    const paused = new Promise<void>(resolve => { release = resolve })
    await page.route('**/api/threads/a', async route => {
      await paused
      if (status === 200) threads[0].title = '甲草稿'
      await route.fulfill({ status, json: status === 200 ? threads[0] : { detail: '旧重命名失败' } })
    })
    const pending = page.waitForRequest('**/api/threads/a')
    await page.getByRole('button', { name: '保存', exact: true }).click()
    const request = await pending
    expect(request.method()).toBe('PATCH')
    expect(request.postDataJSON()).toEqual({ title: '甲草稿' })
    await page.getByRole('button', { name: '乙会话', exact: true }).click()
    await page.getByRole('button', { name: '重命名会话' }).click()
    await page.getByLabel('会话名称').fill('乙草稿')
    const response = page.waitForResponse('**/api/threads/a')
    release()
    await (await response).finished()
    if (status === 200) await expect(page.getByRole('button', { name: '甲草稿', exact: true })).toBeVisible()
    await page.evaluate(() => new Promise<void>(done => requestAnimationFrame(() => requestAnimationFrame(() => done()))))
    await expect(page.getByLabel('会话名称')).toHaveValue('乙草稿')
    await expect(page.getByText('旧重命名失败')).toHaveCount(0)
  })
}
