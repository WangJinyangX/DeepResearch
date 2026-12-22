import { ref, watch, type Ref } from 'vue'
import { api, apiPage, authenticatedFetch, type Publication } from './api'
import { reviewBlocked } from './lifecycle'

type Workspace = { id: string; role: string }
type ReportList = 'published' | 'pending' | 'archived'
type Context = {
  view: Ref<string>
  runId: () => string | undefined
  runGeneration: () => number
  refreshRun: (id: string, generation: number) => Promise<void>
  safely: (action: () => Promise<void>) => Promise<void>
}

export function useReportPublications(workspace: Ref<Workspace | null>, context: Context) {
  const publishedReports = ref<Publication[]>([]), pendingReports = ref<Publication[]>([]), archivedReports = ref<Publication[]>([])
  const reportCursors = ref({ published: '', pending: '', archived: '' }), loadingReportPage = ref(false)
  const selectedPublication = ref<Publication | null>(null)
  const reviewReason = ref(''), reviewRequirement = ref(''), reviewCategory = ref('review_rejected')
  let listVersion = 0, detailVersion = 0

  function select(report: Publication | null) {
    selectedPublication.value = report
    reviewReason.value = reviewRequirement.value = ''
    reviewCategory.value = 'review_rejected'
  }

  function closePublication() {
    detailVersion++
    select(null)
  }

  function clearLists() {
    publishedReports.value = []
    pendingReports.value = []
    archivedReports.value = []
    reportCursors.value = { published: '', pending: '', archived: '' }
  }

  // Returning immediately to the old workspace or page must not revive an in-flight action.
  watch([() => workspace.value?.id, () => workspace.value?.role], () => {
    listVersion++
    loadingReportPage.value = false
    clearLists()
    closePublication()
  }, { flush: 'sync' })
  watch(context.view, (_, previous) => {
    if (previous === 'reports') closePublication()
    else detailVersion++
    listVersion++
    loadingReportPage.value = false
  }, { flush: 'sync' })

  async function refreshPublications(current?: () => boolean) {
    const version = ++listVersion, detail = detailVersion
    const admin = workspace.value?.role === 'admin'
    loadingReportPage.value = true
    try {
      const [published, pending, archived] = await Promise.all([
        apiPage<Publication>('/api/reports'),
        admin ? apiPage<Publication>('/api/reports/pending') : { items: [], next: '' },
        admin ? apiPage<Publication>('/api/reports/archived') : { items: [], next: '' },
      ])
      if (version !== listVersion || (current && !current())) return
      publishedReports.value = published.items
      pendingReports.value = pending.items
      archivedReports.value = archived.items
      reportCursors.value = { published: published.next, pending: pending.next, archived: archived.next }
    } catch (error) {
      if (version !== listVersion || detail !== detailVersion || (current && !current())) return
      clearLists()
      select(null)
      throw error
    } finally {
      if (version === listVersion) loadingReportPage.value = false
    }
  }

  async function loadMoreReports(category: ReportList) {
    const cursor = reportCursors.value[category]
    if (loadingReportPage.value || !cursor) return
    const version = listVersion
    loadingReportPage.value = true
    await context.safely(async () => {
      try {
        const path = category === 'published' ? '/api/reports' : `/api/reports/${category}`
        const page = await apiPage<Publication>(path, cursor)
        if (version !== listVersion) return
        const target = { published: publishedReports, pending: pendingReports, archived: archivedReports }[category]
        const ids = new Set(target.value.map(item => item.id))
        target.value.push(...page.items.filter(item => !ids.has(item.id)))
        reportCursors.value[category] = page.next
      } catch (error) {
        if (version === listVersion) throw error
      } finally {
        if (version === listVersion) loadingReportPage.value = false
      }
    })
  }

  // Snapshot the source run before any request. A later selection owns both the reader and its form.
  async function withSelection(action: (current: () => boolean, epoch: number) => Promise<void>) {
    const version = ++detailVersion, epoch = context.runGeneration(), id = context.runId()
    const current = () => version === detailVersion && epoch === context.runGeneration() && id === context.runId()
    try {
      await action(current, epoch)
    } catch (error) {
      if (current()) throw error
    }
  }

  function openPublication(id: string, reloadList = false) {
    return withSelection(async current => {
      if (reloadList) {
        await refreshPublications(current)
        if (!current()) return
      }
      const report = await api<Publication>(`/api/reports/${id}`)
      if (!current()) return
      select(report)
      context.view.value = 'reports'
    })
  }

  async function submitPublication() {
    const id = context.runId()
    if (!id) return
    await context.safely(() => withSelection(async (current, epoch) => {
      const report = await api<Publication>(`/api/research/runs/${id}/publication`, { method: 'POST' })
      if (!current()) return
      await context.refreshRun(id, epoch)
      if (!current()) return
      await refreshPublications(current)
      if (!current()) return
      select(report)
      context.view.value = 'reports'
    }))
  }

  async function reviewPublication(action: 'approve' | 'reject' | 'withdraw') {
    const report = selectedPublication.value, reason = reviewReason.value.trim()
    if (!report || (action === 'approve' && reviewBlocked(report))) return
    if ((action !== 'approve' || report.validation.quality === 'partial') && !reason) return
    const feedback = action === 'reject' && reviewRequirement.value
      ? { requirement_id: reviewRequirement.value, category: reviewCategory.value } : undefined
    await context.safely(() => withSelection(async (current, epoch) => {
      const updated = await api<Publication>(`/api/reports/${report.id}/${action}`, {
        method: 'POST', ...(reason ? { body: JSON.stringify({ reason, feedback }) } : {}),
      })
      if (!current()) return
      selectedPublication.value = updated
      reviewReason.value = ''
      await refreshPublications(current)
      if (current() && context.runId() === updated.source_run_id) await context.refreshRun(updated.source_run_id, epoch)
    }))
  }

  async function deletePublication() {
    const report = selectedPublication.value
    if (!report || !window.confirm('清理这条已驳回或已撤回的审核记录？此操作不可恢复。')) return
    await context.safely(() => withSelection(async (current, epoch) => {
      const response = await authenticatedFetch(`/api/reports/${report.id}`, { method: 'DELETE' })
      if (!current()) return
      if (!response.ok) throw new Error((await response.json().catch(() => ({ detail: '清理失败' }))).detail)
      select(null)
      await refreshPublications(current)
      if (current() && context.runId() === report.source_run_id) await context.refreshRun(report.source_run_id, epoch)
    }))
  }

  return {
    publishedReports, pendingReports, archivedReports, reportCursors, loadingReportPage,
    selectedPublication, reviewReason, reviewRequirement, reviewCategory,
    refreshPublications, loadMoreReports, openPublication, closePublication,
    submitPublication, reviewPublication, deletePublication,
  }
}
