'use client'
import { DrawerTitle } from '@langgenius/dify-ui/drawer'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTranslation } from 'react-i18next'
import { WorkflowContextProvider } from '@/app/components/workflow/context'
import Run from '@/app/components/workflow/run'
import { useRouter } from '@/next/navigation'

type ILogDetail = {
  appId: string
  runID: string
  onClose: () => void
  canReplay?: boolean
}

const DetailPanel = ({ appId, runID, onClose, canReplay = false }: ILogDetail) => {
  const { t } = useTranslation(['appLog', 'common'])
  const router = useRouter()

  const handleReplay = () => {
    router.push(`/app/${appId}/workflow?replayRunId=${runID}`)
  }

  return (
    <div className="relative flex grow flex-col pt-3">
      <button
        type="button"
        aria-label={t(($) => $['operation.close'], { ns: 'common' })}
        className="absolute inset-e-3 top-4 z-20 border-none bg-transparent p-1 focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
        onClick={onClose}
      >
        <span aria-hidden="true" className="i-ri-close-line size-4 text-text-tertiary" />
      </button>
      <div className="flex items-center bg-components-panel-bg">
        <DrawerTitle className="shrink-0 px-4 py-1 system-xl-semibold text-text-primary">
          {t(($) => $['runDetail.workflowTitle'], { ns: 'appLog' })}
        </DrawerTitle>
        {canReplay && (
          <Tooltip>
            <TooltipTrigger
              render={
                <button
                  type="button"
                  className="me-1 flex size-6 items-center justify-center rounded-md border-none bg-transparent p-0 hover:bg-state-base-hover"
                  aria-label={t(($) => $['runDetail.testWithParams'], { ns: 'appLog' })}
                  onClick={handleReplay}
                >
                  <span
                    aria-hidden="true"
                    className="i-ri-play-large-line size-4 text-text-tertiary"
                  />
                </button>
              }
            />
            <TooltipContent>
              {t(($) => $['runDetail.testWithParams'], { ns: 'appLog' })}
            </TooltipContent>
          </Tooltip>
        )}
      </div>
      <WorkflowContextProvider>
        <Run appId={appId} runOwner={{ kind: 'app', appId }} runId={runID} />
      </WorkflowContextProvider>
    </div>
  )
}

export default DetailPanel
