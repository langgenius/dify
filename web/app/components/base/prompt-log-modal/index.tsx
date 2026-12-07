import type { IChatItem } from '@/app/components/base/chat/chat/type'
import { Dialog, DialogPopup, DialogPortal, DialogTitle } from '@langgenius/dify-ui/dialog'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CopyFeedback } from '@/app/components/base/copy-feedback'
import Card from './card'

type PromptLogModalProps = {
  open?: boolean
  currentLogItem?: IChatItem
  width: number
  onCancel: () => void
}
const PromptLogModal = ({ open, currentLogItem, width, onCancel }: PromptLogModalProps) => {
  const { t } = useTranslation(['common'])
  const hasLog = Boolean(currentLogItem?.log)
  const isDialogOpen = open ?? hasLog
  const [retainedLogItem, setRetainedLogItem] = useState<IChatItem | undefined>(() =>
    isDialogOpen && hasLog ? currentLogItem : undefined,
  )

  if (
    isDialogOpen &&
    hasLog &&
    currentLogItem &&
    (currentLogItem.id !== retainedLogItem?.id || currentLogItem.log !== retainedLogItem?.log)
  ) {
    setRetainedLogItem(currentLogItem)
  }

  const activeLog = retainedLogItem?.log

  return (
    <Dialog
      open={isDialogOpen && Boolean(activeLog)}
      modal={false}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onCancel()
      }}
      onOpenChangeComplete={(nextOpen) => {
        if (!nextOpen) setRetainedLogItem(undefined)
      }}
    >
      <DialogPortal>
        <DialogPopup
          initialFocus={false}
          className="flex flex-col rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-xl"
          style={{
            width: 480,
            position: 'fixed',
            top: 56 + 8,
            left: 8 + (width - 480),
            bottom: 16,
          }}
        >
          <div className="flex h-14 shrink-0 items-center justify-between border-b border-divider-regular ps-6 pe-5">
            <DialogTitle>PROMPT LOG</DialogTitle>
            <div className="flex items-center">
              {activeLog?.length === 1 && (
                <>
                  <CopyFeedback content={activeLog[0]!.text} />
                  <div className="mx-2.5 h-3.5 w-px bg-divider-regular" />
                </>
              )}
              <button
                type="button"
                aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                onClick={onCancel}
                className="flex size-6 items-center justify-center rounded-md border-none bg-transparent p-0 focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-components-button-secondary-accent-border focus-visible:outline-solid"
              >
                <span className="i-ri-close-line size-4 text-text-tertiary" aria-hidden="true" />
              </button>
            </div>
          </div>
          <div className="grow overflow-y-auto p-2">{activeLog && <Card log={activeLog} />}</div>
        </DialogPopup>
      </DialogPortal>
    </Dialog>
  )
}

export default PromptLogModal
