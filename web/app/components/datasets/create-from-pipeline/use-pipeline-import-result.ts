import type { RagPipelineImportResponse } from '@dify/contracts/api/console/rag/types.gen'
import { useMutation } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { usePluginDependencies } from '@/app/components/workflow/plugin-dependency/hooks'
import { toast } from '@/app/notifications'
import { DSLImportStatus } from '@/models/app'
import { useRouter } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'

export function usePipelineImportResult(onSuccess?: () => void, onClose?: () => void) {
  const { t } = useTranslation(['app', 'datasetPipeline'])
  const { push } = useRouter()
  const { handleCheckPluginDependencies } = usePluginDependencies()
  const [pending, setPending] = useState<RagPipelineImportResponse>()
  const confirmingRef = useRef(false)
  const { mutateAsync: confirm, isPending: isConfirming } = useMutation(
    consoleQuery.rag.pipelines.imports.byImportId.confirm.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  function notifyError(message?: string) {
    toast.error(message || t(($) => $['creation.errorTip'], { ns: 'datasetPipeline' }))
  }

  async function handleResult(response: RagPipelineImportResponse) {
    if (response?.status === DSLImportStatus.PENDING) {
      onClose?.()
      setPending(response)
      return
    }
    if (
      !response?.dataset_id ||
      (response.status !== DSLImportStatus.COMPLETED &&
        response.status !== DSLImportStatus.COMPLETED_WITH_WARNINGS)
    ) {
      notifyError(response?.error)
      return
    }
    setPending(undefined)
    onSuccess?.()
    if (!confirmingRef.current) onClose?.()
    if (response.status === DSLImportStatus.COMPLETED_WITH_WARNINGS) {
      toast.warning(
        t(($) => $['creation.caution'], { ns: 'datasetPipeline' }),
        {
          description: t(($) => $['newApp.appCreateDSLWarning'], { ns: 'app' }),
        },
      )
    } else {
      toast.success(t(($) => $['creation.successTip'], { ns: 'datasetPipeline' }))
    }
    if (response.pipeline_id) await handleCheckPluginDependencies(response.pipeline_id, true)
    push(`/datasets/${response.dataset_id}/pipeline`)
  }

  async function onDSLConfirm() {
    if (!pending || confirmingRef.current) return
    confirmingRef.current = true
    try {
      await handleResult(await confirm({ params: { import_id: pending.id } }))
    } catch (error) {
      notifyError(getErrorMessage(error))
    } finally {
      confirmingRef.current = false
    }
  }

  return {
    handleResult,
    notifyError,
    isConfirming,
    showConfirmModal: Boolean(pending),
    versions: pending && {
      importedVersion: pending.imported_dsl_version,
      systemVersion: pending.current_dsl_version,
    },
    onDSLConfirm,
    handleCancelConfirm: () => {
      if (!confirmingRef.current) setPending(undefined)
    },
  }
}
