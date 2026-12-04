'use client'
import type { FC } from 'react'
import type { IInputTypeIconProps } from './input-type-icon'
import type { useKeyboardSortable } from '@/app/components/base/keyboard-sortable/use-keyboard-sortable'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { RiDeleteBinLine, RiDraggable, RiEditLine } from '@remixicon/react'
import * as React from 'react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import Badge from '@/app/components/base/badge'
import IconTypeIcon from './input-type-icon'

type ItemProps = {
  className?: string
  readonly?: boolean
  name: string
  label: string
  required: boolean
  type: string
  onEdit: () => void
  onRemove: () => void
  canDrag?: boolean
  dragHandleProps?: ReturnType<ReturnType<typeof useKeyboardSortable>['getHandleProps']>
}

const VarItem: FC<ItemProps> = ({
  className,
  readonly,
  name,
  label,
  required,
  type,
  onEdit,
  onRemove,
  canDrag,
  dragHandleProps,
}) => {
  const { t } = useTranslation(['common'])
  const [isDeleting, setIsDeleting] = useState(false)

  return (
    <div
      className={cn(
        'group relative mb-1 flex h-8.5 w-full items-center rounded-lg border-[0.5px] border-components-panel-border-subtle bg-components-panel-on-panel-item-bg ps-2.5 pe-3 shadow-xs last-of-type:mb-0 hover:bg-components-panel-on-panel-item-bg-hover hover:shadow-sm',
        isDeleting && 'border-state-destructive-border hover:bg-state-destructive-hover',
        readonly && 'cursor-not-allowed',
        className,
      )}
    >
      <span
        aria-hidden
        className={cn(
          'i-custom-vender-line-development-brackets-x h-6 w-6',
          cn(
            'me-1 size-4 shrink-0 text-text-accent',
            canDrag && 'group-focus-within:opacity-0 group-hover:opacity-0',
          ),
        )}
      />
      {canDrag && (
        <IconButton
          {...dragHandleProps}
          aria-label={dragHandleProps?.['aria-label'] ?? name}
          className="handle pointer-events-none absolute inset-s-1.5 cursor-grab opacity-0 group-focus-within:pointer-events-auto group-focus-within:opacity-100 group-hover:pointer-events-auto group-hover:opacity-100 focus-visible:pointer-events-auto focus-visible:opacity-100 aria-pressed:bg-state-accent-hover"
        >
          <RiDraggable aria-hidden="true" className="size-4 text-text-tertiary" />
        </IconButton>
      )}
      <div className="flex w-0 grow items-center">
        <div className="truncate" title={`${name} · ${label}`}>
          <span className="system-sm-medium text-text-secondary">{name}</span>
          <span className="px-1 system-xs-regular text-text-quaternary">·</span>
          <span className="system-xs-medium text-text-tertiary">{label}</span>
        </div>
      </div>
      <div className="flex shrink-0 items-center">
        <div className="flex items-center">
          {required && <Badge text="required" />}
          <span className="ps-2 pe-1 system-xs-regular text-text-tertiary">{type}</span>
          <IconTypeIcon type={type as IInputTypeIconProps['type']} className="text-text-tertiary" />
        </div>
        {!readonly && (
          <div className="flex items-center justify-end rounded-lg">
            <button
              type="button"
              aria-label={t(($) => $['operation.edit'], { ns: 'common' })}
              className="me-1 flex size-6 items-center justify-center rounded-md border-none bg-transparent p-0 hover:bg-black/5 focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
              onClick={onEdit}
            >
              <RiEditLine className="size-4 text-text-tertiary" aria-hidden="true" />
            </button>
            <button
              type="button"
              aria-label={t(($) => $['operation.delete'], { ns: 'common' })}
              className="flex size-6 items-center justify-center border-none bg-transparent p-0 text-text-tertiary hover:text-text-destructive focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-state-destructive-border focus-visible:outline-solid"
              onClick={onRemove}
              onMouseOver={() => setIsDeleting(true)}
              onFocus={() => setIsDeleting(true)}
              onMouseLeave={() => setIsDeleting(false)}
              onBlur={() => setIsDeleting(false)}
            >
              <RiDeleteBinLine className="size-4" aria-hidden="true" />
            </button>
          </div>
        )}
      </div>
    </div>
  )
}

export default VarItem
