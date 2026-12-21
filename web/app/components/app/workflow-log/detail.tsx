'use client'
import type { Ref } from 'react'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { SheetHeader, SheetHeaderCloseButton, SheetTitle } from '@langgenius/dify-ui/sheet'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { WorkflowContextProvider } from '@/app/components/workflow/context'
import Run from '@/app/components/workflow/run'
import { useRouter } from '@/next/navigation'

type ILogDetail = {
  appId: string
  runID: string
  canReplay?: boolean
  closeButtonRef?: Ref<HTMLButtonElement>
}

const DetailPanel = ({ appId, runID, canReplay = false, closeButtonRef }: ILogDetail) => {
  const { t } = useTranslation(['appLog', 'common'])
  const router = useRouter()

  const handleReplay = () => {
    router.push(`/app/${appId}/workflow?replayRunId=${runID}`)
  }

  return (
    <>
      <SheetHeader>
        <div className="flex items-center gap-1">
          <SheetTitle>{t(($) => $['runDetail.workflowTitle'], { ns: 'appLog' })}</SheetTitle>
          {canReplay && (
            <Tooltip>
              <TooltipTrigger
                render={
                  <IconButton
                    size="md"
                    aria-label={t(($) => $['runDetail.testWithParams'], { ns: 'appLog' })}
                    onClick={handleReplay}
                  >
                    <span aria-hidden="true" className="i-ri-play-large-line size-4" />
                  </IconButton>
                }
              />
              <TooltipContent>
                {t(($) => $['runDetail.testWithParams'], { ns: 'appLog' })}
              </TooltipContent>
            </Tooltip>
          )}
        </div>
        <SheetHeaderCloseButton
          ref={closeButtonRef}
          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
        />
      </SheetHeader>
      <div className="flex min-h-0 flex-1 flex-col">
        <Suspense fallback={null}>
          <WorkflowContextProvider>
            <Run
              appId={appId}
              runOwner={{ kind: 'app', appId }}
              runId={runID}
              subagentCalls="published"
            />
          </WorkflowContextProvider>
        </Suspense>
      </div>
    </>
  )
}

export default DetailPanel
