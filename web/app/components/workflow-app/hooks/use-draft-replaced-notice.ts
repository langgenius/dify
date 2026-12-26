import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { toast } from '@/app/notifications'

export const useDraftReplacedNotice = () => {
  const { t } = useTranslation(['workflow'])
  const workflowStore = useWorkflowStore()

  // The page may learn of one replacement twice: from the other pages and from a refused save.
  return useCallback(
    (replacementId: string | null) => {
      const { noticedReplacementId } = workflowStore.getState()
      if (replacementId === noticedReplacementId) return
      workflowStore.setState({ noticedReplacementId: replacementId })
      toast.info(t(($) => $['collaboration.draftReplaced'], { ns: 'workflow' }))
    },
    [t, workflowStore],
  )
}
