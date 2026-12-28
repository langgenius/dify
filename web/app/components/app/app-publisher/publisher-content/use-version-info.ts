import type { WorkflowResponse } from '@dify/contracts/api/console/apps/types.gen'
import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'

type VersionInfoUpdate = {
  id?: string
  title: string
  releaseNotes: string
}

export function useVersionInfo({
  appId,
  publishedWorkflow,
  onClosePublisher,
}: {
  appId?: string
  publishedWorkflow?: WorkflowResponse | null
  onClosePublisher: () => void
}) {
  const { t } = useTranslation(['workflowHistory'])
  const [isOpen, setIsOpen] = useState(false)
  const { mutateAsync: updateWorkflow } = useMutation(
    consoleQuery.apps.byAppId.workflows.byWorkflowId.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  function openEditor() {
    if (!publishedWorkflow) return

    onClosePublisher()
    setIsOpen(true)
  }

  async function updateVersionInfo(params: VersionInfoUpdate) {
    if (!appId || !params.id) return

    try {
      await updateWorkflow({
        params: { app_id: appId, workflow_id: params.id },
        body: { marked_name: params.title, marked_comment: params.releaseNotes },
      })
      toast.success(t(($) => $['versionHistory.action.updateSuccess'], { ns: 'workflowHistory' }))
    } catch (error) {
      toast.error(
        getErrorMessage(error) ??
          t(($) => $['versionHistory.action.updateFailure'], { ns: 'workflowHistory' }),
      )
    } finally {
      setIsOpen(false)
    }
  }

  return {
    closeEditor: () => setIsOpen(false),
    isOpen,
    openEditor,
    updateVersionInfo,
  }
}
