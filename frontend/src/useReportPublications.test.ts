import { afterEach, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { api, apiPage, authenticatedFetch, type Publication } from './api'
import { verificationContract } from './lifecycle'
import { useReportPublications } from './useReportPublications'

vi.mock('./api', () => ({ api: vi.fn(), apiPage: vi.fn(), authenticatedFetch: vi.fn() }))

afterEach(() => {
  vi.resetAllMocks()
  vi.unstubAllGlobals()
})

function setup() {
  const workspace = ref({ id: 'first', role: 'admin' }), view = ref('research')
  const run = { id: 'source', generation: 1 }
  const refreshRun = vi.fn(async (_id: string, _epoch: number) => {})
  vi.mocked(apiPage).mockResolvedValue({ items: [], next: '' })
  const state = useReportPublications(workspace, {
    view, refreshRun, runId: () => run.id, runGeneration: () => run.generation, safely: operation => operation(),
  })
  return { ...state, workspace, view, run, refreshRun }
}

function report(id: string, status: Publication['status'] = 'pending'): Publication {
  return {
    id, status, source_run_id: 'source', topic: 'sample', author_subject: 'writer',
    report_markdown: 'sample report', sources: [], content_sha256: 'a'.repeat(64),
    submitted_at: '2026-01-01T00:00:00Z', reviewed_by: '', reviewed_at: '', review_reason: '',
    withdrawn_by: '', withdrawn_at: '', withdrawal_reason: '',
    validation: { quality: 'complete', verification_contract: verificationContract },
  }
}

function deferred<T>() {
  let resolve!: (value: T) => void, reject!: (error: Error) => void
  const promise = new Promise<T>((done, fail) => { resolve = done; reject = fail })
  return { promise, resolve, reject }
}

it('submits the selected run and opens its review after refreshing the run and lists', async () => {
  const state = setup()
  const pending = report('queued')
  vi.mocked(api).mockResolvedValueOnce(pending)
  vi.mocked(apiPage).mockResolvedValueOnce({ items: [], next: '' }).mockResolvedValueOnce({ items: [pending], next: 'next' })
  await state.submitPublication()
  expect(api).toHaveBeenCalledWith('/api/research/runs/source/publication', { method: 'POST' })
  expect(state.refreshRun).toHaveBeenCalledWith('source', 1)
  expect(state.pendingReports.value).toEqual([pending])
  expect(state.view.value).toBe('reports')
  expect(state.selectedPublication.value).toEqual(pending)

  vi.mocked(apiPage).mockResolvedValueOnce({ items: [pending, report('older')], next: '' })
  await state.loadMoreReports('pending')
  expect(apiPage).toHaveBeenLastCalledWith('/api/reports/pending', 'next')
  expect(state.pendingReports.value.map(item => item.id)).toEqual(['queued', 'older'])
  expect(state.reportCursors.value.pending).toBe('')
})

it('never refreshes a replacement run after the original submission resolves', async () => {
  const state = setup(), response = deferred<Publication>()
  vi.mocked(api).mockReturnValueOnce(response.promise)
  const submit = state.submitPublication()
  state.run.id = 'other'
  state.run.generation++
  response.resolve(report('old'))
  await submit
  expect(state.refreshRun).not.toHaveBeenCalled()
  expect(apiPage).not.toHaveBeenCalled()
  expect(state.selectedPublication.value).toBeNull()
  expect(state.view.value).toBe('research')
})

it('leaves a newer page alone when submission is already refreshing the run', async () => {
  const state = setup(), started = deferred<void>(), refresh = deferred<void>()
  vi.mocked(api).mockResolvedValueOnce(report('old'))
  state.refreshRun.mockImplementationOnce(() => { started.resolve(); return refresh.promise })
  const submit = state.submitPublication()
  await started.promise
  state.view.value = 'documents'
  refresh.resolve()
  await submit
  expect(apiPage).not.toHaveBeenCalled()
  expect(state.view.value).toBe('documents')
})

it('discards a late submission list even on an immediate return to the same workspace', async () => {
  const state = setup(), started = deferred<void>(), page = deferred<{ items: Publication[]; next: string }>()
  vi.mocked(api).mockResolvedValueOnce(report('old'))
  vi.mocked(apiPage).mockImplementationOnce(() => { started.resolve(); return page.promise })
  const submit = state.submitPublication()
  await started.promise
  state.workspace.value.id = 'second'
  state.workspace.value.id = 'first'
  page.resolve({ items: [report('old', 'published')], next: 'old-cursor' })
  await submit
  expect(state.publishedReports.value).toEqual([])
  expect(state.reportCursors.value.published).toBe('')
  expect(state.selectedPublication.value).toBeNull()
  expect(state.view.value).toBe('research')
})

it('keeps the approval gate and sends the selected requirement and trimmed rejection reason', async () => {
  const state = setup(), pending = report('a')
  pending.validation.quality = 'partial'
  state.selectedPublication.value = pending
  await state.reviewPublication('approve')
  state.reviewReason.value = '  missing figures  '
  pending.evidence_status = 'needs_review'
  await state.reviewPublication('approve')
  expect(api).not.toHaveBeenCalled()
  state.reviewRequirement.value = 'req'
  state.reviewCategory.value = 'retrieval_miss'
  vi.mocked(api).mockResolvedValueOnce(report('a', 'rejected'))
  await state.reviewPublication('reject')
  expect(api).toHaveBeenCalledWith('/api/reports/a/reject', {
    method: 'POST', body: JSON.stringify({ reason: 'missing figures', feedback: { requirement_id: 'req', category: 'retrieval_miss' } }),
  })
  expect(state.selectedPublication.value?.status).toBe('rejected')
  expect(state.reviewReason.value).toBe('')
  expect(state.refreshRun).toHaveBeenCalledWith('source', 1)
})

it('does not overwrite another opened report or its feedback with a late approval', async () => {
  const state = setup(), response = deferred<Publication>()
  state.view.value = 'reports'
  state.selectedPublication.value = report('a')
  vi.mocked(api).mockReturnValueOnce(response.promise).mockResolvedValueOnce(report('b'))
  const review = state.reviewPublication('approve')
  expect(api).toHaveBeenCalledWith('/api/reports/a/approve', { method: 'POST' })
  await state.openPublication('b')
  state.reviewReason.value = 'for b'
  response.resolve(report('a', 'published'))
  await review
  expect(state.selectedPublication.value?.id).toBe('b')
  expect(state.reviewReason.value).toBe('for b')
  expect(apiPage).not.toHaveBeenCalled()
  expect(state.refreshRun).not.toHaveBeenCalled()
})

it('keeps a closed review closed and ignores errors from obsolete requests', async () => {
  const state = setup(), response = deferred<Publication>()
  state.view.value = 'reports'
  state.selectedPublication.value = report('a', 'published')
  state.reviewReason.value = 'obsolete'
  vi.mocked(api).mockReturnValueOnce(response.promise)
  const withdraw = state.reviewPublication('withdraw')
  expect(api).toHaveBeenCalledWith('/api/reports/a/withdraw', { method: 'POST', body: JSON.stringify({ reason: 'obsolete' }) })
  state.closePublication()
  response.reject(new Error('old failure'))
  await withdraw
  expect(state.selectedPublication.value).toBeNull()
  expect(state.reviewReason.value).toBe('')
})

it('requires confirmation and preserves current delete errors before refreshing a successful cleanup', async () => {
  const state = setup(), confirm = vi.fn().mockReturnValueOnce(false).mockReturnValue(true)
  vi.stubGlobal('window', { confirm })
  state.selectedPublication.value = report('a', 'withdrawn')
  await state.deletePublication()
  expect(authenticatedFetch).not.toHaveBeenCalled()
  vi.mocked(authenticatedFetch).mockResolvedValueOnce(Response.json({ detail: 'still in use' }, { status: 409 }))
  await expect(state.deletePublication()).rejects.toThrow('still in use')
  expect(state.selectedPublication.value?.id).toBe('a')
  vi.mocked(authenticatedFetch).mockResolvedValueOnce(new Response(null, { status: 204 }))
  await state.deletePublication()
  expect(authenticatedFetch).toHaveBeenLastCalledWith('/api/reports/a', { method: 'DELETE' })
  expect(state.selectedPublication.value).toBeNull()
  expect(apiPage).toHaveBeenCalledWith('/api/reports/archived')
  expect(state.refreshRun).toHaveBeenCalledWith('source', 1)
})

it('does not clear a newer selection when a delayed delete succeeds', async () => {
  const state = setup(), response = deferred<Response>()
  vi.stubGlobal('window', { confirm: () => true })
  state.view.value = 'reports'
  state.selectedPublication.value = report('a', 'rejected')
  vi.mocked(authenticatedFetch).mockReturnValueOnce(response.promise)
  const cleanup = state.deletePublication()
  vi.mocked(api).mockResolvedValueOnce(report('b'))
  await state.openPublication('b')
  response.resolve(new Response(null, { status: 204 }))
  await cleanup
  expect(state.selectedPublication.value?.id).toBe('b')
  expect(apiPage).not.toHaveBeenCalled()
  expect(state.refreshRun).not.toHaveBeenCalled()
})

it('does not navigate on a late open after a role change and limits the next refresh to published reports', async () => {
  const state = setup(), response = deferred<Publication>()
  vi.mocked(api).mockReturnValueOnce(response.promise)
  const open = state.openPublication('a')
  state.workspace.value.role = 'viewer'
  response.resolve(report('a'))
  await open
  expect(state.view.value).toBe('research')
  expect(state.selectedPublication.value).toBeNull()
  await state.refreshPublications()
  expect(apiPage).toHaveBeenCalledTimes(1)
  expect(apiPage).toHaveBeenCalledWith('/api/reports')
})

it('does not reopen an old report after leaving during the return from documents', async () => {
  const state = setup(), response = deferred<{items: Publication[]; next: string}>()
  state.view.value = 'reports'
  vi.mocked(apiPage).mockReturnValueOnce(response.promise)
  vi.mocked(api).mockResolvedValueOnce(report('old'))
  const returning = state.openPublication('old', true)
  expect(apiPage).toHaveBeenCalledWith('/api/reports')
  state.view.value = 'research'
  response.resolve({ items: [report('old')], next: '' })
  await returning
  expect(api).not.toHaveBeenCalled()
  expect(state.selectedPublication.value).toBeNull()
  expect(state.view.value).toBe('research')
})

it('clears the old review form when leaving during deletion', async () => {
  const state = setup(), response = deferred<Response>()
  vi.stubGlobal('window', { confirm: () => true })
  state.view.value = 'reports'
  state.selectedPublication.value = report('gone', 'rejected')
  state.reviewReason.value = 'old review'
  vi.mocked(authenticatedFetch).mockReturnValueOnce(response.promise)
  const pending = state.deletePublication()
  state.view.value = 'research'
  state.view.value = 'reports'
  response.resolve(new Response(null, { status: 204 }))
  await pending
  expect(state.selectedPublication.value).toBeNull()
  expect(state.reviewReason.value).toBe('')
})
