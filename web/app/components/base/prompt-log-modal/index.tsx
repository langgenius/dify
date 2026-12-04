import type { FC } from 'react'
import type { IChatItem } from '@/app/components/base/chat/chat/type'
import { useClickAway } from 'ahooks'
import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { CopyFeedback } from '@/app/components/base/copy-feedback'
import Card from './card'

type PromptLogModalProps = {
  currentLogItem?: IChatItem
  width: number
  onCancel: () => void
}
const PromptLogModal: FC<PromptLogModalProps> = ({ currentLogItem, width, onCancel }) => {
  const { t } = useTranslation(['common'])
  const ref = useRef(null)
  const mountedRef = useRef(false)

  useClickAway(() => {
    if (mountedRef.current) onCancel()
  }, ref)

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  if (!currentLogItem || !currentLogItem.log) return null

  return (
    <div
      className="relative z-10 flex flex-col rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-xl"
      style={{
        width: 480,
        position: 'fixed',
        top: 56 + 8,
        left: 8 + (width - 480),
        bottom: 16,
      }}
      ref={ref}
    >
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-divider-regular ps-6 pe-5">
        <div className="text-base font-semibold text-text-primary">PROMPT LOG</div>
        <div className="flex items-center">
          {currentLogItem.log?.length === 1 && (
            <>
              <CopyFeedback content={currentLogItem.log[0]!.text} />
              <div className="mx-2.5 h-3.5 w-px bg-divider-regular" />
            </>
          )}
          <button
            type="button"
            aria-label={t(($) => $['operation.close'], { ns: 'common' })}
            onClick={onCancel}
            className="flex size-6 items-center justify-center rounded-md border-none bg-transparent p-0 focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-components-button-secondary-accent-border focus-visible:outline-solid"
          >
            <span className="i-ri-close-line size-4 text-text-tertiary" aria-hidden="true" />
          </button>
        </div>
      </div>
      <div className="grow overflow-y-auto p-2">
        <Card log={currentLogItem.log} />
      </div>
    </div>
  )
}

export default PromptLogModal
