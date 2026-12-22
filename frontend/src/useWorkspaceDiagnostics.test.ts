import { afterEach, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { api } from './api'
import { useWorkspaceDiagnostics } from './useWorkspaceDiagnostics'

vi.mock('./api', () => ({ api: vi.fn() }))
const request = vi.mocked(api)
afterEach(() => {
  vi.resetAllMocks()
  vi.unstubAllGlobals()
})

const letter = {
  run_id: 'first-run', category: 'failure', message: '故障甲', failed_at: '2026-01-01T00:00:00Z',
  recovery_status: 'pending', can_recover: true,
}

function setup() {
  const workspace = ref<{ id: string; role: string } | null>({ id: 'first', role: 'admin' })
  return { workspace, ...useWorkspaceDiagnostics(workspace, action => action()) }
}

function pause() {
  let resolve!: (data: unknown) => void, reject!: (error: Error) => void
  request.mockReturnValueOnce(new Promise((done, fail) => { resolve = done; reject = fail }))
  return { resolve, reject }
}

it('clears diagnostics immediately on role changes and ignores replies even after restoring the role', async () => {
  const state = setup()
  request.mockResolvedValueOnce({ completed: 11 }).mockResolvedValueOnce([letter])
  await state.refreshMetrics()
  await state.refreshDeadLetters()
  expect(state.metrics.value?.completed).toBe(11)
  expect(state.deadLetters.value).toEqual([letter])
  const metrics = pause(), loading = state.refreshMetrics()
  const letters = pause(), polling = state.pollDeadLetters()
  state.workspace.value!.role = 'viewer'
  expect(state.metrics.value).toBeNull()
  expect(state.deadLetters.value).toEqual([])
  await state.refreshDeadLetters()
  await state.pollDeadLetters()
  state.workspace.value!.role = 'admin'
  metrics.reject(new Error('旧请求错误'))
  letters.resolve([letter])
  await Promise.all([loading, polling])
  expect(state.metrics.value).toBeNull()
  expect(state.deadLetters.value).toEqual([])
  expect(request).toHaveBeenCalledTimes(4)
})

it('does not let a slow poll replace the result after recovery', async () => {
  const state = setup()
  vi.stubGlobal('window', { confirm: () => true })
  const letters = pause(), polling = state.pollDeadLetters()
  await state.pollDeadLetters()
  expect(request).toHaveBeenCalledTimes(1)
  request.mockResolvedValueOnce({}).mockResolvedValueOnce([{ ...letter, recovery_status: 'retrying' }])
  await state.recoverDeadLetter(letter)
  expect(request).toHaveBeenNthCalledWith(2, '/api/workspaces/first/dead-letters/first-run/recover', { method: 'POST' })
  expect(request).toHaveBeenLastCalledWith('/api/workspaces/first/dead-letters')
  letters.resolve([letter])
  await polling
  expect(state.deadLetters.value[0].recovery_status).toBe('retrying')
})

it('does not refresh another workspace after a recovery and surfaces current errors', async () => {
  const state = setup()
  vi.stubGlobal('window', { confirm: () => true })
  const recovery = pause(), pending = state.recoverDeadLetter(letter)
  state.workspace.value = { id: 'second', role: 'admin' }
  recovery.resolve({})
  await pending
  expect(request).toHaveBeenCalledTimes(1)
  request.mockRejectedValueOnce(new Error('加载失败'))
  await expect(state.pollDeadLetters()).rejects.toThrow('加载失败')
  request.mockResolvedValueOnce([])
  await state.pollDeadLetters()
  expect(request).toHaveBeenCalledTimes(3)
  expect(request).toHaveBeenLastCalledWith('/api/workspaces/second/dead-letters')
})
