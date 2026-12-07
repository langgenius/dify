import type { FC } from 'react'
import type { IChatItem } from '@/app/components/base/chat/chat/type'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Dialog,
  DialogBackdrop,
  DialogPopup,
  DialogPortal,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useClickAway } from 'ahooks'
import { useRef, useState } from 'react'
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
const MessageLogModal: FC<MessageLogModalProps> = ({
  open,
  appId,
  currentLogItem,
  defaultTab = 'DETAIL',
  width,
  fixedWidth,
  onCancel,
}) => {
  const { t } = useTranslation(['appLog', 'common'])
  const ref = useRef(null)
  const hasLog = Boolean(currentLogItem?.workflow_run_id)
  const isDialogOpen = !fixedWidth && (open ?? hasLog)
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

  useClickAway(() => {
    if (fixedWidth) onCancel()
  }, ref)

  const activeTab = isRunActiveTab(defaultTab) ? defaultTab : 'DETAIL'

  if (!fixedWidth) {
    const activeLogItem = retainedLogItem?.workflow_run_id ? retainedLogItem : undefined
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

  if (!currentLogItem || !currentLogItem.workflow_run_id) return null

  return (
    <div
      className={cn(
        'relative z-10',
        'flex flex-col rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg pt-3 shadow-xl',
      )}
      style={{
        width,
        marginRight: 8,
      }}
      ref={ref}
    >
      <h1 className="shrink-0 px-4 py-1 system-xl-semibold text-text-primary">
        {t(($) => $['runDetail.title'], { ns: 'appLog' })}
      </h1>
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
        runId={currentLogItem.workflow_run_id}
      />
    </div>
  )
}

export default MessageLogModal
