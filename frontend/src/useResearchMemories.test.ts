import { afterEach, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { api } from './api'
import { useResearchMemories } from './useResearchMemories'

vi.mock('./api', () => ({ api: vi.fn() }))
afterEach(() => { vi.resetAllMocks() })

const request = vi.mocked(api)
const account = { id: 'pref', kind: 'preference', content: '简洁回答', created_at: '2026-01-01' }
const summary = { id: 'run', kind: 'semantic', content: '研究摘要', created_at: '2026-01-01' }

function setup() {
  const workspace = ref<{ id: string; role: string } | null>({ id: 'first', role: 'researcher' })
  return { workspace, ...useResearchMemories(workspace, operation => operation()) }
}

function pauseRequest() {
  let resolve!: (data: unknown) => void, reject!: (error: Error) => void
  request.mockReturnValueOnce(new Promise((done, fail) => { resolve = done; reject = fail }))
  return { resolve, reject }
}

it('invalidates pending loads on a role change even when the original role is immediately restored', async () => {
  const state = setup()
  request.mockResolvedValueOnce([account, summary])
  await state.refreshMemories()
  const delayed = pauseRequest()
  const pending = state.refreshMemories()
  state.workspace.value!.role = 'viewer'
  expect(state.memories.value).toEqual([])
  state.workspace.value!.role = 'researcher'
  delayed.resolve([account, summary])
  await pending
  expect(state.memories.value).toEqual([])
})

it('keeps account preferences across workspaces and clears the editor and pending loads on logout', async () => {
  const state = setup()
  state.preference.value = '草稿'
  state.editingMemory.value = account.id
  state.workspace.value = { id: 'second', role: 'researcher' }
  request.mockResolvedValueOnce([account])
  await state.refreshMemories()
  expect(state.memories.value).toEqual([account])
  expect(state.preference.value).toBe('草稿')
  const delayed = pauseRequest()
  const pending = state.refreshMemories()
  state.workspace.value = null
  delayed.resolve([account])
  await pending
  expect(state.memories.value).toEqual([])
  expect(state.preference.value).toBe('')
  expect(state.editingMemory.value).toBe('')
})

it('does not restore a deleted entry or report an obsolete error after a newer list arrives', async () => {
  const state = setup()
  const first = pauseRequest()
  const oldLoad = state.refreshMemories()
  const second = pauseRequest()
  const oldError = state.refreshMemories()
  request.mockResolvedValueOnce(undefined).mockResolvedValueOnce([account])
  await state.deleteMemory(summary.id)
  expect(request).toHaveBeenNthCalledWith(3, '/api/memories/run', { method: 'DELETE' })
  expect(request).toHaveBeenLastCalledWith('/api/memories')
  first.resolve([summary, account])
  second.reject(new Error('superseded'))
  await Promise.all([oldLoad, oldError])
  expect(state.memories.value).toEqual([account])
})

it('clearing memories invalidates the refresh after saving a research summary', async () => {
  const state = setup()
  request.mockResolvedValueOnce(undefined)
  const delayed = pauseRequest()
  const pending = state.saveRunMemory('source')
  await vi.waitFor(() => expect(request).toHaveBeenCalledTimes(2))
  expect(request).toHaveBeenNthCalledWith(1, '/api/research/runs/source/memory', { method: 'POST' })
  state.editingMemory.value = account.id
  state.preference.value = '未提交的偏好'
  state.clearMemories()
  delayed.resolve([summary])
  await pending
  expect(state.memories.value).toEqual([])
  expect(state.editingMemory.value).toBe('')
  expect(state.preference.value).toBe('未提交的偏好')
})

it('ignores a late save after switching away and back without resetting the draft or starting a load', async () => {
  const state = setup()
  state.preference.value = '草稿'
  const delayed = pauseRequest()
  const pending = state.saveMemory()
  expect(request).toHaveBeenCalledWith('/api/memories', {
    method: 'POST', body: JSON.stringify({ content: '草稿' }),
  })
  state.workspace.value = { id: 'second', role: 'researcher' }
  state.workspace.value = { id: 'first', role: 'researcher' }
  delayed.resolve(account)
  await pending
  expect(request).toHaveBeenCalledTimes(1)
  expect(state.preference.value).toBe('草稿')
})

it('keeps newly typed text when a save completes and clears an unchanged edit only on success', async () => {
  const state = setup()
  state.editingMemory.value = account.id
  state.preference.value = account.content
  const delayed = pauseRequest()
  const pending = state.saveMemory()
  expect(request).toHaveBeenCalledWith('/api/memories/pref', {
    method: 'PUT', body: JSON.stringify({ content: account.content }),
  })
  state.preference.value = '下一版'
  request.mockResolvedValueOnce([account])
  delayed.resolve({ ok: true })
  await pending
  expect(state.preference.value).toBe('下一版')
  request.mockRejectedValueOnce(new Error('保存失败'))
  await expect(state.saveMemory()).rejects.toThrow('保存失败')
  expect(state.preference.value).toBe('下一版')
  expect(state.editingMemory.value).toBe(account.id)
  request.mockResolvedValueOnce({ ok: true }).mockResolvedValueOnce([{ ...account, content: '下一版' }])
  await state.saveMemory()
  expect(state.memories.value[0].content).toBe('下一版')
  expect(state.preference.value).toBe('')
  expect(state.editingMemory.value).toBe('')
})
