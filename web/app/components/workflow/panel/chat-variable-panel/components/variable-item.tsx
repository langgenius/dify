import type { ConversationVariable } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { RiDeleteBinLine, RiEditLine } from '@remixicon/react'
import { capitalize } from 'es-toolkit/string'
import { memo, useState } from 'react'
import { useTranslation } from 'react-i18next'

type VariableItemProps = {
  item: ConversationVariable
  onEdit: (item: ConversationVariable) => void
  onDelete: (item: ConversationVariable) => void
}

const VariableItem = ({ item, onEdit, onDelete }: VariableItemProps) => {
  const { t } = useTranslation(['common'])
  const [destructive, setDestructive] = useState(false)
  return (
    <div
      className={cn(
        'mb-1 rounded-lg border border-components-panel-border-subtle bg-components-panel-on-panel-item-bg px-2.5 py-2 shadow-xs hover:bg-components-panel-on-panel-item-bg-hover',
        destructive && 'border-state-destructive-border hover:bg-state-destructive-hover',
      )}
    >
      <div className="flex items-center justify-between">
        <div className="flex grow items-center gap-1">
          <span
            aria-hidden
            className="i-custom-vender-line-others-bubble-x size-4 text-util-colors-teal-teal-700"
          />
          <div className="system-sm-medium text-text-primary">{item.name}</div>
          <div className="system-xs-medium text-text-tertiary">{capitalize(item.value_type)}</div>
        </div>
        <div className="flex shrink-0 items-center gap-1 text-text-tertiary">
          <button
            type="button"
            aria-label={t(($) => $['operation.edit'], { ns: 'common' })}
            className="flex items-center justify-center rounded-lg border-none bg-transparent p-1 text-inherit hover:bg-state-base-hover hover:text-text-secondary focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
            onClick={() => onEdit(item)}
          >
            <RiEditLine className="size-4" aria-hidden="true" />
          </button>
          <button
            type="button"
            aria-label={t(($) => $['operation.delete'], { ns: 'common' })}
            className="flex items-center justify-center rounded-lg border-none bg-transparent p-1 text-inherit hover:bg-state-destructive-hover hover:text-text-destructive focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-state-destructive-border focus-visible:outline-solid"
            onClick={() => onDelete(item)}
            onMouseOver={() => setDestructive(true)}
            onFocus={() => setDestructive(true)}
            onMouseOut={() => setDestructive(false)}
            onBlur={() => setDestructive(false)}
          >
            <RiDeleteBinLine className="size-4" aria-hidden="true" />
          </button>
        </div>
      </div>
      <div className="truncate system-xs-regular text-text-tertiary">{item.description}</div>
    </div>
  )
}

export default memo(VariableItem)
