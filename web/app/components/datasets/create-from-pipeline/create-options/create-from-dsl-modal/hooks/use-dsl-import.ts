import type { RagPipelineImportResponse } from '@dify/contracts/api/console/rag/types.gen'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useMutation } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { prepareNewPipeline } from '@/app/components/rag-pipeline/utils/imported-draft'
import { usePluginDependencies } from '@/app/components/workflow/plugin-dependency/hooks'
import { toast } from '@/app/notifications'
import { DSLImportMode, DSLImportStatus } from '@/models/app'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { runWithCleanup } from '@/utils/run-with-cleanup'

export const CreateFromDSLModalTab = {
  FROM_FILE: 'from-file',
  FROM_URL: 'from-url',
} as const

export type CreateFromDSLModalTab =
  (typeof CreateFromDSLModalTab)[keyof typeof CreateFromDSLModalTab]
type UseDSLImportOptions = {
  activeTab?: CreateFromDSLModalTab
  dslUrl?: string
  onSuccess?: () => void
  onClose?: () => void
}
type DSLVersions = {
  importedVersion: string
  systemVersion: string
}
export const useDSLImport = ({
  activeTab = CreateFromDSLModalTab.FROM_FILE,
  dslUrl = '',
  onSuccess,
  onClose,
}: UseDSLImportOptions) => {
  const navigate = useNavigate()
  const { t } = useTranslation(['app', 'datasetPipeline'])
  const [currentFile, setCurrentFile] = useState<File>()
  const [fileContent, setFileContent] = useState<string>()
  const [currentTab, setCurrentTab] = useState(activeTab)
  const [dslUrlValue, setDslUrlValue] = useState(dslUrl)
  const [showConfirmModal, setShowConfirmModal] = useState(false)
  const [versions, setVersions] = useState<DSLVersions>()
  const [importId, setImportId] = useState<string>()
  const [isConfirming, setIsConfirming] = useState(false)
  const { handleCheckPluginDependencies } = usePluginDependencies()
  const isCreatingRef = useRef(false)
  const confirmModalTimeout = useTimeout()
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
  const notifyError = useCallback(
    (message?: string) => {
      toast.error(message || t(($) => $['creation.errorTip'], { ns: 'datasetPipeline' }))
    },
    [t],
  )
  const readFile = useCallback((file: File) => {
    const reader = new FileReader()
    reader.onload = (event) => {
      const content = event.target?.result
      setFileContent(content as string)
    }
    reader.readAsText(file)
  }, [])
  const handleFile = useCallback(
    (file?: File) => {
      setCurrentFile(file)
      if (file) readFile(file)
      if (!file) setFileContent('')
    },
    [readFile],
  )
  const openImportedPipeline = useCallback(
    async ({ pipeline_id, dataset_id }: RagPipelineImportResponse) => {
      if (pipeline_id) {
        await prepareNewPipeline(pipeline_id, handleCheckPluginDependencies)
      }
      void navigate(`/datasets/${dataset_id}/pipeline`)
    },
    [handleCheckPluginDependencies, navigate],
  )
  const onCreate = useCallback(async () => {
    if (currentTab === CreateFromDSLModalTab.FROM_FILE && !currentFile) return
    if (currentTab === CreateFromDSLModalTab.FROM_URL && !dslUrlValue) return
    if (isCreatingRef.current) return
    isCreatingRef.current = true
    return await runWithCleanup(
      async () => {
        try {
          let response
          if (currentTab === CreateFromDSLModalTab.FROM_FILE) {
            response = await importDSL({
              body: { mode: DSLImportMode.YAML_CONTENT, yaml_content: fileContent || '' },
            })
          }
          if (currentTab === CreateFromDSLModalTab.FROM_URL) {
            response = await importDSL({
              body: { mode: DSLImportMode.YAML_URL, yaml_url: dslUrlValue || '' },
            })
          }
          if (!response) {
            notifyError()
            return
          }
          const { id, status, imported_dsl_version, current_dsl_version } = response
          if (
            status === DSLImportStatus.COMPLETED ||
            status === DSLImportStatus.COMPLETED_WITH_WARNINGS
          ) {
            onSuccess?.()
            onClose?.()
            toast(
              t(
                ($) =>
                  $[
                    status === DSLImportStatus.COMPLETED
                      ? 'creation.successTip'
                      : 'creation.caution'
                  ],
                { ns: 'datasetPipeline' },
              ),
              {
                type: status === DSLImportStatus.COMPLETED ? 'success' : 'warning',
                description:
                  status === DSLImportStatus.COMPLETED_WITH_WARNINGS &&
                  t(($) => $['newApp.appCreateDSLWarning'], { ns: 'app' }),
              },
            )
            await openImportedPipeline(response)
          } else if (status === DSLImportStatus.PENDING) {
            setVersions({
              importedVersion: imported_dsl_version ?? '',
              systemVersion: current_dsl_version ?? '',
            })
            onClose?.()
            confirmModalTimeout.start(300, () => {
              setShowConfirmModal(true)
            })
            setImportId(id)
          } else {
            notifyError(response.error)
          }
        } catch (error) {
          notifyError(getErrorMessage(error)?.trim() || undefined)
        }
      },
      () => {
        isCreatingRef.current = false
      },
    )
  }, [
    currentTab,
    currentFile,
    dslUrlValue,
    fileContent,
    importDSL,
    t,
    notifyError,
    onSuccess,
    onClose,
    confirmModalTimeout,
    openImportedPipeline,
  ])
  const onCreateRef = useRef(onCreate)
  useEffect(() => {
    onCreateRef.current = onCreate
  }, [onCreate])
  const createAppTimeout = useTimeout()
  const handleCreateApp = useCallback(() => {
    createAppTimeout.start(300, () => {
      void onCreateRef.current()
    })
  }, [createAppTimeout])
  const onDSLConfirm = useCallback(async () => {
    if (!importId) return
    setIsConfirming(true)
    return await runWithCleanup(
      async () => {
        try {
          const response = await importDSLConfirm({ params: { import_id: importId } })
          if (!response) {
            notifyError()
            return
          }
          const { status, error } = response
          if (
            status === DSLImportStatus.COMPLETED ||
            status === DSLImportStatus.COMPLETED_WITH_WARNINGS
          ) {
            onSuccess?.()
            setShowConfirmModal(false)
            await openImportedPipeline(response)
          } else if (status === DSLImportStatus.FAILED) {
            notifyError(error)
          }
        } catch (error) {
          notifyError(getErrorMessage(error)?.trim() || undefined)
        }
      },
      () => {
        setIsConfirming(false)
      },
    )
  }, [importId, importDSLConfirm, notifyError, onSuccess, openImportedPipeline])
  const handleCancelConfirm = useCallback(() => {
    setShowConfirmModal(false)
  }, [])
  const buttonDisabled = useMemo(() => {
    if (currentTab === CreateFromDSLModalTab.FROM_FILE) return !currentFile
    if (currentTab === CreateFromDSLModalTab.FROM_URL) return !dslUrlValue
    return false
  }, [currentTab, currentFile, dslUrlValue])
  return {
    // State
    currentFile,
    currentTab,
    dslUrlValue,
    showConfirmModal,
    versions,
    buttonDisabled,
    isConfirming,
    // Actions
    setCurrentTab,
    setDslUrlValue,
    handleFile,
    handleCreateApp,
    onDSLConfirm,
    handleCancelConfirm,
  }
}
