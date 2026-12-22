import { ref, watch, type Ref } from 'vue'
import { api } from './api'

type Memory = {
  id: string
  kind: 'preference' | 'profile' | 'semantic'
  content: string
  created_at: string
}

export function useResearchMemories(
  workspace: Ref<{ id: string; role: string } | null>,
  safely: (operation: () => Promise<void>) => Promise<void>,
) {
  const memories = ref<Memory[]>([])
  const preference = ref(''), editingMemory = ref('')
  let generation = 0, listVersion = 0

  function invalidateList() {
    generation++
    listVersion++
    memories.value = []
  }

  function clearMemories() {
    invalidateList()
    // The saved entry is gone. Text typed during the purge is still an unsaved draft.
    editingMemory.value = ''
  }

  // Draft preferences follow the account, but the list also contains workspace-specific summaries.
  watch([() => workspace.value?.id, () => workspace.value?.role], () => {
    if (workspace.value) invalidateList()
    else {
      clearMemories()
      preference.value = ''
    }
  }, { flush: 'sync' })

  async function refreshMemories() {
    const version = ++listVersion
    try {
      const rows = await api<Memory[]>('/api/memories')
      if (version === listVersion) memories.value = rows
    } catch (error) {
      if (version === listVersion) throw error
    }
  }

  function change(path: string, init: RequestInit, onSaved?: () => void) {
    const scope = generation
    return safely(async () => {
      try {
        await api(path, init)
        if (scope !== generation) return
        onSaved?.()
        await refreshMemories()
      } catch (error) {
        if (scope === generation) throw error
      }
    })
  }

  function saveMemory() {
    const id = editingMemory.value, content = preference.value
    if (!content.trim()) return
    return change(id ? `/api/memories/${id}` : '/api/memories', {
      method: id ? 'PUT' : 'POST', body: JSON.stringify({ content }),
    }, () => {
      if (editingMemory.value === id && preference.value === content) {
        preference.value = editingMemory.value = ''
      }
    })
  }

  function deleteMemory(id: string) {
    return change(`/api/memories/${id}`, { method: 'DELETE' })
  }

  function saveRunMemory(id: string) {
    return change(`/api/research/runs/${id}/memory`, { method: 'POST' })
  }

  return { memories, preference, editingMemory, clearMemories, refreshMemories, saveMemory, deleteMemory, saveRunMemory }
}
