'use client'
import { useMutation } from '@tanstack/react-query'
import { useMemo, useRef, useState } from 'react'
import { DSLImportMode } from '@/models/app'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { usePipelineImportResult } from '../../../use-pipeline-import-result'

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
export const useDSLImport = ({
  activeTab = CreateFromDSLModalTab.FROM_FILE,
  dslUrl = '',
  onSuccess,
  onClose,
}: UseDSLImportOptions) => {
  const { handleResult, notifyError, ...confirmation } = usePipelineImportResult(onSuccess, onClose)
  const [currentFile, setCurrentFile] = useState<File>()
  const [currentTab, setCurrentTab] = useState(activeTab)
  const [dslUrlValue, setDslUrlValue] = useState(dslUrl)
  const isCreatingRef = useRef(false)
  const { mutateAsync: importDSL } = useMutation(
    consoleQuery.rag.pipelines.imports.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const handleCreateApp = async () => {
    if (currentTab === CreateFromDSLModalTab.FROM_URL && !dslUrlValue) return
    if (isCreatingRef.current) return
    isCreatingRef.current = true
    try {
      if (currentTab === CreateFromDSLModalTab.FROM_FILE) {
        if (!currentFile) return
        await handleResult(
          await importDSL({
            body: { mode: DSLImportMode.YAML_CONTENT, yaml_content: await currentFile.text() },
          }),
        )
      } else {
        await handleResult(
          await importDSL({ body: { mode: DSLImportMode.YAML_URL, yaml_url: dslUrlValue } }),
        )
      }
    } catch (error) {
      notifyError(getErrorMessage(error)?.trim())
    } finally {
      isCreatingRef.current = false
    }
  }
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
    ...confirmation,
    buttonDisabled,
    // Actions
    setCurrentTab,
    setDslUrlValue,
    handleFile: setCurrentFile,
    handleCreateApp,
  }
}
