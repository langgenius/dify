import type { SnippetWorkflow } from '@/types/snippet'
import type { FetchWorkflowDraftResponse } from '@/types/workflow'

// Only the next editor opening can use the import result. Drop it if navigation is abandoned.
const NAVIGATION_TIMEOUT = 15_000

function createDraftHandoff<T>() {
  let pending: { id: string; draft: T; timer: ReturnType<typeof setTimeout> } | undefined

  function clear() {
    clearTimeout(pending?.timer)
    pending = undefined
  }

  function prepare(id: string, draft: T) {
    clear()
    pending = { id, draft, timer: setTimeout(clear, NAVIGATION_TIMEOUT) }
  }

  function take(id: string) {
    const entry = pending
    if (!entry) return undefined
    if (entry.id !== id) {
      clear()
      return undefined
    }
    // Strict Mode can replay the editor's mount effect in the same turn.
    queueMicrotask(() => {
      if (pending === entry) clear()
    })
    return entry.draft
  }

  return { prepare, take }
}

export const importedPipelineDraft = createDraftHandoff<FetchWorkflowDraftResponse>()
export const importedSnippetDraft = createDraftHandoff<SnippetWorkflow>()
