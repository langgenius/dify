'use client'
import type { StructuredOutput } from '../../../../../llm/types'
import type { ValueSelector } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { memo, useEffect, useRef } from 'react'
import Field from './field'

type Props = {
  className?: string
  root: { nodeId?: string; nodeName?: string; attrName: string; attrAlias?: string }
  payload: StructuredOutput
  readonly?: boolean
  onSelect?: (valueSelector: ValueSelector) => void
  onHovering?: (value: boolean) => void
}

export const PickerPanelMain = ({
  className,
  root,
  payload,
  readonly,
  onHovering,
  onSelect,
}: Props) => {
  const leaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    return () => {
      if (leaveTimerRef.current !== null) clearTimeout(leaveTimerRef.current)
    }
  }, [])

  const handleMouseEnter = () => {
    if (leaveTimerRef.current !== null) {
      clearTimeout(leaveTimerRef.current)
      leaveTimerRef.current = null
    }
    onHovering?.(true)
  }

  const handleMouseLeave = () => {
    if (leaveTimerRef.current !== null) clearTimeout(leaveTimerRef.current)
    leaveTimerRef.current = setTimeout(() => {
      leaveTimerRef.current = null
      onHovering?.(false)
    }, 100)
  }
  const schema = payload.schema
  const fieldNames = Object.keys(schema.properties)
  return (
    <div className={cn(className)} onMouseEnter={handleMouseEnter} onMouseLeave={handleMouseLeave}>
      {/* Root info */}
      <div className="flex items-center justify-between px-2 py-1">
        <div className="flex">
          {root.nodeName && (
            <>
              <div className="max-w-25 truncate system-sm-medium text-text-tertiary">
                {root.nodeName}
              </div>
              <div className="system-sm-medium text-text-tertiary">.</div>
            </>
          )}
          <div className="system-sm-medium text-text-secondary">{root.attrName}</div>
        </div>
        <div
          className="ms-2 truncate system-xs-regular text-text-tertiary"
          title={root.attrAlias || 'object'}
        >
          {root.attrAlias || 'object'}
        </div>
      </div>
      {fieldNames.map((name) => (
        <Field
          key={name}
          name={name}
          payload={schema.properties[name]!}
          readonly={readonly}
          valueSelector={[root.nodeId!, root.attrName]}
          onSelect={onSelect}
        />
      ))}
    </div>
  )
}

const PickerPanel = ({ className, ...props }: Props) => {
  return (
    <div
      className={cn(
        'w-74 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-1 shadow-lg backdrop-blur-[5px]',
        className,
      )}
    >
      <PickerPanelMain {...props} />
    </div>
  )
}
export default memo(PickerPanel)
