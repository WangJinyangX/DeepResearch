import { ref, watch, type Ref } from 'vue'
import { api } from './api'

type DeadLetter = {
  run_id: string
  category: string
  message: string
  failed_at: string
  recovery_status: string
  can_recover: boolean
}

export function useWorkspaceDiagnostics(
  workspace: Ref<{ id: string; role: string } | null>,
  safely: (operation: () => Promise<void>) => Promise<void>,
) {
  const metrics = ref<Record<string, any> | null>(null)
  const deadLetters = ref<DeadLetter[]>([])
  let generation = 0, metricsVersion = 0, lettersVersion = 0
  let loadingLetters = false

  watch([() => workspace.value?.id, () => workspace.value?.role], () => {
    generation++
    metricsVersion++
    lettersVersion++
    loadingLetters = false
    metrics.value = null
    deadLetters.value = []
  }, { flush: 'sync' })

  async function refreshMetrics() {
    const version = ++metricsVersion
    try {
      const data = await api('/api/metrics')
      if (version === metricsVersion) metrics.value = data
    } catch (error) {
      if (version === metricsVersion) throw error
    }
  }

  async function refreshDeadLetters() {
    const current = workspace.value
    if (current?.role !== 'admin') return
    const version = ++lettersVersion
    loadingLetters = true
    try {
      const rows = await api<DeadLetter[]>(`/api/workspaces/${current.id}/dead-letters`)
      if (version === lettersVersion) deadLetters.value = rows
    } catch (error) {
      if (version === lettersVersion) throw error
    } finally {
      if (version === lettersVersion) loadingLetters = false
    }
  }

  function pollDeadLetters() {
    if (!loadingLetters && workspace.value?.role === 'admin') return safely(refreshDeadLetters)
  }

  function recoverDeadLetter(item: DeadLetter) {
    const current = workspace.value
    if (current?.role !== 'admin' || !window.confirm('确认从检查点恢复此死信任务？')) return
    const scope = generation
    return safely(async () => {
      try {
        await api(`/api/workspaces/${current.id}/dead-letters/${item.run_id}/recover`, { method: 'POST' })
        if (scope === generation) await refreshDeadLetters()
      } catch (error) {
        if (scope === generation) throw error
      }
    })
  }

  return { metrics, deadLetters, refreshMetrics, refreshDeadLetters, pollDeadLetters, recoverDeadLetter }
}
