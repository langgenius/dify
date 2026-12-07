import type { IChatItem } from '@/app/components/base/chat/chat/type'
import {
  Dialog,
  DialogBackdrop,
  DialogPopup,
  DialogPortal,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import Run from '@/app/components/workflow/run'

type RunActiveTab = 'RESULT' | 'DETAIL' | 'TRACING'

const isRunActiveTab = (tab: string): tab is RunActiveTab =>
  tab === 'RESULT' || tab === 'DETAIL' || tab === 'TRACING'

type MessageLogModalProps = {
  open?: boolean
  appId: string
  currentLogItem?: IChatItem
  defaultTab?: string
  width: number
  fixedWidth?: boolean
  onCancel: () => void
}
const MessageLogModal = ({
  open,
  appId,
  currentLogItem,
  defaultTab = 'DETAIL',
  width,
  fixedWidth,
  onCancel,
}: MessageLogModalProps) => {
  const { t } = useTranslation(['appLog', 'common'])
  const [portalContainer, setPortalContainer] = useState<HTMLDivElement | null>(null)
  const hasLog = Boolean(currentLogItem?.workflow_run_id)
  const isDialogOpen = open ?? hasLog
  const [retainedLogItem, setRetainedLogItem] = useState<IChatItem | undefined>(() =>
    isDialogOpen && hasLog ? currentLogItem : undefined,
  )

  if (
    isDialogOpen &&
    hasLog &&
    currentLogItem &&
    (currentLogItem.id !== retainedLogItem?.id ||
      currentLogItem.workflow_run_id !== retainedLogItem?.workflow_run_id)
  ) {
    setRetainedLogItem(currentLogItem)
  }

  const activeLogItem = retainedLogItem?.workflow_run_id ? retainedLogItem : undefined
  const activeTab = isRunActiveTab(defaultTab) ? defaultTab : 'DETAIL'

  if (!fixedWidth) {
    return (
      <Dialog
        open={isDialogOpen && Boolean(activeLogItem)}
        onOpenChange={(nextOpen) => {
          if (!nextOpen) onCancel()
        }}
        onOpenChangeComplete={(nextOpen) => {
          if (!nextOpen) setRetainedLogItem(undefined)
        }}
      >
        <DialogPortal>
          <DialogBackdrop className="bg-transparent" />
          <DialogPopup className="fixed inset-s-[max(8px,calc(100vw-1136px))] top-16 bottom-4 flex w-120 max-w-[calc(100vw-16px)] flex-col overflow-hidden overscroll-contain rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg pt-3 shadow-xl">
            {activeLogItem?.workflow_run_id && (
              <>
                <div className="shrink-0 px-4 py-1">
                  <DialogTitle>{t(($) => $['runDetail.title'], { ns: 'appLog' })}</DialogTitle>
                </div>
                <button
                  type="button"
                  aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                  className="absolute inset-e-3 top-4 z-20 border-none bg-transparent p-1 focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
                  onClick={onCancel}
                >
                  <span className="i-ri-close-line size-4 text-text-tertiary" aria-hidden="true" />
                </button>
                <Run
                  appId={appId}
                  hideResult
                  activeTab={activeTab}
                  runOwner={{ kind: 'app', appId }}
                  runId={activeLogItem.workflow_run_id}
                />
              </>
            )}
          </DialogPopup>
        </DialogPortal>
      </Dialog>
    )
  }

  return (
    <div ref={setPortalContainer} className="contents">
      <Dialog
        open={isDialogOpen && Boolean(activeLogItem)}
        modal={false}
        onOpenChange={(nextOpen) => {
          if (!nextOpen) onCancel()
        }}
        onOpenChangeComplete={(nextOpen) => {
          if (!nextOpen) setRetainedLogItem(undefined)
        }}
      >
        {portalContainer && (
          <DialogPortal container={portalContainer} className="contents">
            <DialogPopup
              initialFocus={false}
              className="flex flex-col rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg pt-3 shadow-xl"
              style={{
                width,
                marginRight: 8,
              }}
            >
              {activeLogItem?.workflow_run_id && (
                <>
                  <div className="shrink-0 px-4 py-1">
                    <DialogTitle>{t(($) => $['runDetail.title'], { ns: 'appLog' })}</DialogTitle>
                  </div>
                  <button
                    type="button"
                    aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                    className="absolute inset-e-3 top-4 z-20 border-none bg-transparent p-1 focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
                    onClick={onCancel}
                  >
                    <span
                      className="i-ri-close-line size-4 text-text-tertiary"
                      aria-hidden="true"
                    />
                  </button>
                  <Run
                    appId={appId}
                    hideResult
                    activeTab={activeTab}
                    runOwner={{ kind: 'app', appId }}
                    runId={activeLogItem.workflow_run_id}
                  />
                </>
              )}
            </DialogPopup>
          </DialogPortal>
        )}
      </Dialog>
    </div>
  )
}

export default MessageLogModal
