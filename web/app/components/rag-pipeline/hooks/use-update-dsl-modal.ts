import { useMutation } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { knowledgePipelineIdentityAtom } from '@/app/components/workflow/editor-resource/state'
import { usePluginDependencies } from '@/app/components/workflow/plugin-dependency/hooks'
import { toast } from '@/app/notifications'
import { DSLImportMode, DSLImportStatus } from '@/models/app'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { usePipelineRefreshDraft } from './use-pipeline-refresh-draft'

type VersionInfo = {
  importedVersion: string
  systemVersion: string
}
type UseUpdateDSLModalParams = {
  onCancel: () => void
  onImport?: () => void
}
const isCompletedStatus = (status: DSLImportStatus): boolean =>
  status === DSLImportStatus.COMPLETED || status === DSLImportStatus.COMPLETED_WITH_WARNINGS
export const useUpdateDSLModal = ({ onCancel, onImport }: UseUpdateDSLModalParams) => {
  const { t } = useTranslation(['workflow'] as const)
  const { handleRefreshWorkflowDraft } = usePipelineRefreshDraft()
  const { pipelineId } = useAtomValue(knowledgePipelineIdentityAtom)
  const { handleCheckPluginDependencies } = usePluginDependencies()
  const { mutateAsync: importDSL } = useMutation(
    consoleQuery.rag.pipelines.imports.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: importDSLConfirm } = useMutation(
    consoleQuery.rag.pipelines.imports.byImportId.confirm.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const [currentFile, setCurrentFile] = useState<File>()
  const [loading, setLoading] = useState(false)
  const [versions, setVersions] = useState<VersionInfo>()
  const [importId, setImportId] = useState<string>()
  const isCreatingRef = useRef(false)
  const notifyError = useCallback(
    (message?: string) => {
      setLoading(false)
      toast.error(message || t(($) => $['common.importFailure'], { ns: 'workflow' }))
    },
    [t],
  )
  const completeImport = useCallback(
    async (
      pipelineId: string | null | undefined,
      status: DSLImportStatus = DSLImportStatus.COMPLETED,
    ) => {
      if (!pipelineId) {
        notifyError()
        return
      }
      // The import is saved; a failed canvas reload leaves the old graph on screen.
      handleRefreshWorkflowDraft()
      onImport?.()
      const isWarning = status === DSLImportStatus.COMPLETED_WITH_WARNINGS
      toast(
        t(($) => $[isWarning ? 'common.importWarning' : 'common.importSuccess'], {
          ns: 'workflow',
        }),
        {
          type: isWarning ? 'warning' : 'success',
          description: isWarning && t(($) => $['common.importWarningDetails'], { ns: 'workflow' }),
        },
      )
      await handleCheckPluginDependencies(pipelineId, true)
      setLoading(false)
      onCancel()
    },
    [handleRefreshWorkflowDraft, onImport, t, handleCheckPluginDependencies, onCancel, notifyError],
  )
  const showVersionMismatch = useCallback(
    (id: string, importedVersion?: string, systemVersion?: string) => {
      setLoading(false)
      setVersions({
        importedVersion: importedVersion ?? '',
        systemVersion: systemVersion ?? '',
      })
      setImportId(id)
    },
    [],
  )
  const handleImport = useCallback(async () => {
    if (isCreatingRef.current || !currentFile || !pipelineId) return
    isCreatingRef.current = true
    try {
      setLoading(true)
      const response = await importDSL({
        body: {
          mode: DSLImportMode.YAML_CONTENT,
          yaml_content: await currentFile.text(),
          pipeline_id: pipelineId,
        },
      })
      const { id, status, pipeline_id, imported_dsl_version, current_dsl_version } = response
      if (isCompletedStatus(status)) await completeImport(pipeline_id, status)
      else if (status === DSLImportStatus.PENDING)
        showVersionMismatch(id, imported_dsl_version, current_dsl_version)
      else notifyError(response.error)
    } catch (error) {
      notifyError(getErrorMessage(error)?.trim() || undefined)
    } finally {
      isCreatingRef.current = false
    }
  }, [currentFile, pipelineId, importDSL, completeImport, showVersionMismatch, notifyError])
  const onUpdateDSLConfirm = useCallback(async () => {
    if (!importId || isCreatingRef.current) return
    isCreatingRef.current = true
    setLoading(true)
    try {
      const { status, pipeline_id, error } = await importDSLConfirm({
        params: { import_id: importId },
      })
      if (isCompletedStatus(status)) {
        await completeImport(pipeline_id, status)
        return
      }
      notifyError(error)
    } catch (error) {
      notifyError(getErrorMessage(error)?.trim() || undefined)
    } finally {
      isCreatingRef.current = false
      setLoading(false)
    }
  }, [importId, importDSLConfirm, completeImport, notifyError])
  return {
    currentFile,
    handleFile: setCurrentFile,
    showErrorModal: Boolean(importId),
    loading,
    versions,
    handleImport,
    onUpdateDSLConfirm,
  }
}
