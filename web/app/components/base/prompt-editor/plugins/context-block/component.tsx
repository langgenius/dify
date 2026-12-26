import type { Dataset } from '../../types'
import type { EventEmitter, EventEmitterValue } from '@/context/event-emitter'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useEventEmitterContextContext } from '@/context/event-emitter'
import { UPDATE_DATASETS_EVENT_EMITTER } from '../../constants'
import { useSelectOrDelete, useTrigger } from '../../hooks'
import { DELETE_CONTEXT_BLOCK_COMMAND } from './commands'

type ContextBlockComponentProps = {
  nodeKey: string
  datasets?: Dataset[]
  onAddContext: () => void
  canNotAddContext?: boolean
}

function DatasetUpdates({
  eventEmitter,
  onUpdate,
}: {
  eventEmitter: EventEmitter<EventEmitterValue>
  onUpdate: (datasets: Dataset[]) => void
}) {
  eventEmitter.useSubscription((event) => {
    if (typeof event === 'string') return

    if (event.type === UPDATE_DATASETS_EVENT_EMITTER && Array.isArray(event.payload))
      onUpdate(event.payload)
  })

  return null
}

const ContextBlockComponent = ({
  nodeKey,
  datasets = [],
  onAddContext,
  canNotAddContext,
}: ContextBlockComponentProps) => {
  const { t } = useTranslation(['common'])
  const [ref, isSelected] = useSelectOrDelete<HTMLSpanElement>(
    nodeKey,
    DELETE_CONTEXT_BLOCK_COMMAND,
    {
      notifyOnRangeDelete: true,
    },
  )
  const [triggerRef, open, setOpen] = useTrigger<HTMLButtonElement>()
  const { eventEmitter } = useEventEmitterContextContext()
  const [localDatasets, setLocalDatasets] = useState<Dataset[]>(datasets)

  return (
    <span
      className={`group inline-flex h-5 items-center rounded-[5px] border border-transparent bg-util-colors-purple-purple-50 ps-1 pe-0.5 text-util-colors-purple-purple-700 hover:bg-util-colors-purple-purple-100 ${open ? 'bg-util-colors-purple-purple-100' : ''} ${isSelected && 'border-util-colors-purple-purple-400!'} `}
      ref={ref}
    >
      {eventEmitter && <DatasetUpdates eventEmitter={eventEmitter} onUpdate={setLocalDatasets} />}
      <span
        className="me-1 i-custom-vender-solid-files-file-05 h-3.5 w-3.5"
        data-testid="file-icon"
      />
      <span className="me-1 text-xs font-medium">
        {t(($) => $['promptEditor.context.item.title'], { ns: 'common' })}
      </span>
      {!canNotAddContext && (
        <Popover open={open} onOpenChange={setOpen}>
          <PopoverTrigger
            render={
              <button
                type="button"
                aria-label={t(($) => $['promptEditor.context.item.title'], { ns: 'common' })}
                className={`flex size-4 items-center justify-center rounded border-none p-0 text-[11px] font-semibold ${open ? 'bg-[#6938EF] text-text-primary-on-surface' : 'bg-background-default-lighter group-hover:bg-components-panel-bg group-hover:shadow-xs'} `}
                ref={triggerRef}
                onClick={(e) => e.preventDefault()}
              >
                {localDatasets.length}
              </button>
            }
          />
          <PopoverContent
            align="end"
            sideOffset={3}
            alignOffset={-147}
            className="border-none bg-transparent shadow-none"
          >
            <div className="w-90 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg">
              <div className="p-4">
                <div className="mb-2 text-xs font-medium text-text-tertiary">
                  {t(($) => $['promptEditor.context.modal.title'], {
                    ns: 'common',
                    num: localDatasets.length,
                  })}
                </div>
                <div className="max-h-67.5 overflow-y-auto">
                  {localDatasets.map((dataset) => (
                    <div key={dataset.id} className="flex h-8 items-center">
                      <div className="me-2 flex h-6 w-6 shrink-0 items-center justify-center rounded-md border-[0.5px] border-components-panel-border-subtle bg-util-colors-indigo-indigo-50">
                        <span
                          className="i-custom-vender-solid-files-folder h-4 w-4 text-util-colors-indigo-indigo-600"
                          data-testid="folder-icon"
                        />
                      </div>
                      <div className="truncate text-sm text-text-primary" title="">
                        {dataset.name}
                      </div>
                    </div>
                  ))}
                </div>
                <button
                  type="button"
                  className="flex h-8 items-center border-none bg-transparent p-0 text-start text-text-accent focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
                  onClick={onAddContext}
                >
                  <div className="me-2 flex h-6 w-6 shrink-0 items-center justify-center rounded-md border-[0.5px] border-divider-regular">
                    <span className="i-ri-add-line h-3.5 w-3.5" aria-hidden="true" />
                  </div>
                  <div className="text-[13px] font-medium" title="">
                    {t(($) => $['promptEditor.context.modal.add'], { ns: 'common' })}
                  </div>
                </button>
              </div>
              <div className="rounded-b-xl border-t-[0.5px] border-divider-subtle bg-background-section px-4 py-3 text-xs text-text-tertiary">
                {t(($) => $['promptEditor.context.modal.footer'], { ns: 'common' })}
              </div>
            </div>
          </PopoverContent>
        </Popover>
      )}
    </span>
  )
}

export default ContextBlockComponent
