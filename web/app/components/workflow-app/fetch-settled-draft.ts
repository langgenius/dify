import type { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { fetchAppWorkflowDraft } from '@/service/workflow'

type SettledDraft = {
  response: Awaited<ReturnType<typeof fetchAppWorkflowDraft>>
  /** The canvas took this very import while the answer was on its way, and may hold edits of it. */
  isShown: boolean
}

/**
 * The saved draft, read at a time when the canvas took no other import. Answers can arrive out of
 * order, and an import's id does not say which is newer, so an overtaken answer is asked for again.
 */
export async function fetchSettledDraft(
  appId: string,
  workflowStore: ReturnType<typeof useWorkflowStore>,
): Promise<SettledDraft> {
  const { draftReplacementId: before } = workflowStore.getState()
  const response = await fetchAppWorkflowDraft(appId)
  const { draftReplacementId: now } = workflowStore.getState()
  if (now === before) return { response, isShown: false }
  if (now === (response.graph?.replacement_id ?? null)) return { response, isShown: true }
  return fetchSettledDraft(appId, workflowStore)
}
