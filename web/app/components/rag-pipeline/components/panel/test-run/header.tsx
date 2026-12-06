import { IconButton } from '@langgenius/dify-ui/icon-button'
import { RiCloseLine } from '@remixicon/react'
import * as React from 'react'
import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { useWorkflowInteractions } from '@/app/components/workflow/hooks/use-workflow-panel-interactions'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'

const Header = () => {
  const workflowStore = useWorkflowStore()

  const { t } = useTranslation(['common', 'datasetPipeline'])
  const { handleCancelDebugAndPreviewPanel } = useWorkflowInteractions()

  const handleClose = useCallback(() => {
    const { isPreparingDataSource, setIsPreparingDataSource } = workflowStore.getState()
    if (isPreparingDataSource) setIsPreparingDataSource?.(false)
    handleCancelDebugAndPreviewPanel()
  }, [workflowStore, handleCancelDebugAndPreviewPanel])

  return (
    <div className="flex items-center gap-x-2 ps-4 pe-3 pt-4">
      <div className="grow ps-1 pe-8 system-xl-semibold text-text-primary">
        {t(($) => $['testRun.title'], { ns: 'datasetPipeline' })}
      </div>
      <IconButton
        size="lg"
        aria-label={t(($) => $['operation.close'], { ns: 'common' })}
        className="shrink-0"
        onClick={handleClose}
      >
        <RiCloseLine aria-hidden="true" className="size-4 text-text-tertiary" />
      </IconButton>
    </div>
  )
}

export default React.memo(Header)
