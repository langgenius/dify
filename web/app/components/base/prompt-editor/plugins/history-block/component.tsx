import type { RoleName } from '../../types'
import type { EventEmitter, EventEmitterValue } from '@/context/event-emitter'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useEventEmitterContextContext } from '@/context/event-emitter'
import { UPDATE_HISTORY_EVENT_EMITTER } from '../../constants'
import { useSelectOrDelete, useTrigger } from '../../hooks'
import { DELETE_HISTORY_BLOCK_COMMAND } from './commands'

type HistoryBlockComponentProps = {
  nodeKey: string
  roleName?: RoleName
  onEditRole: () => void
}

function HistoryUpdates({
  eventEmitter,
  onUpdate,
}: {
  eventEmitter: EventEmitter<EventEmitterValue>
  onUpdate: (roleName: RoleName) => void
}) {
  eventEmitter.useSubscription((event) => {
    if (typeof event === 'string') return

    if (
      event.type === UPDATE_HISTORY_EVENT_EMITTER &&
      event.payload &&
      typeof event.payload === 'object'
    )
      onUpdate(event.payload as RoleName)
  })

  return null
}

const HistoryBlockComponent = ({
  nodeKey,
  roleName = { user: '', assistant: '' },
  onEditRole,
}: HistoryBlockComponentProps) => {
  const { t } = useTranslation(['common'])
  const [ref, isSelected] = useSelectOrDelete<HTMLSpanElement>(
    nodeKey,
    DELETE_HISTORY_BLOCK_COMMAND,
    {
      notifyOnRangeDelete: true,
    },
  )
  const [triggerRef, open, setOpen] = useTrigger<HTMLButtonElement>()
  const { eventEmitter } = useEventEmitterContextContext()
  const [localRoleName, setLocalRoleName] = useState<RoleName>(roleName)

  return (
    <span
      className={`group inline-flex h-5 items-center rounded-[5px] border border-transparent ps-1 pe-0.5 text-util-colors-pink-pink-700 hover:bg-util-colors-pink-pink-100 ${open ? 'bg-util-colors-pink-pink-100' : 'bg-util-colors-pink-pink-50'} ${isSelected && 'border-util-colors-pink-pink-400!'} `}
      ref={ref}
    >
      {eventEmitter && <HistoryUpdates eventEmitter={eventEmitter} onUpdate={setLocalRoleName} />}
      <span
        aria-hidden
        className="me-1 i-custom-vender-solid-general-message-clock-circle h-3.5 w-3.5"
      />
      <span className="me-1 text-xs font-medium">
        {t(($) => $['promptEditor.history.item.title'], { ns: 'common' })}
      </span>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger
          render={
            <button
              type="button"
              aria-label={t(($) => $['operation.more'], { ns: 'common' })}
              className={`flex size-4 items-center justify-center rounded ${open ? 'bg-[#DD2590] text-text-primary-on-surface' : 'bg-background-default-lighter group-hover:bg-components-panel-bg group-hover:shadow-xs'} `}
              ref={triggerRef}
              onClick={(e) => e.preventDefault()}
            >
              <span aria-hidden="true" className="i-ri-more-fill size-3" />
            </button>
          }
        />
        <PopoverContent
          side="top"
          align="end"
          sideOffset={4}
          alignOffset={-148}
          className="border-none bg-transparent shadow-none"
        >
          <div className="w-90 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg">
            <div className="p-4">
              <div className="mb-2 text-xs font-medium text-text-tertiary">
                {t(($) => $['promptEditor.history.modal.title'], { ns: 'common' })}
              </div>
              <div className="flex items-center text-sm text-text-secondary">
                <div className="me-1 w-20 text-xs font-semibold">{localRoleName?.user}</div>
                {t(($) => $['promptEditor.history.modal.user'], { ns: 'common' })}
              </div>
              <div className="flex items-center text-sm text-text-secondary">
                <div className="me-1 w-20 text-xs font-semibold">{localRoleName?.assistant}</div>
                {t(($) => $['promptEditor.history.modal.assistant'], { ns: 'common' })}
              </div>
            </div>
            <button
              type="button"
              className="w-full rounded-b-xl border-t border-divider-subtle px-4 py-3 text-start text-xs text-text-accent"
              onClick={onEditRole}
            >
              {t(($) => $['promptEditor.history.modal.edit'], { ns: 'common' })}
            </button>
          </div>
        </PopoverContent>
      </Popover>
    </span>
  )
}

export default HistoryBlockComponent
