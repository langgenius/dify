'use client'
import type { FC } from 'react'
import type { Field as FieldType } from '../../../../../llm/types'
import type { ValueSelector } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { RiMoreFill } from '@remixicon/react'
import * as React from 'react'
import { useTranslation } from 'react-i18next'
import { Type } from '../../../../../llm/types'
import { getFieldType } from '../../../../../llm/utils'
import TreeIndentLine from '../tree-indent-line'

const MAX_DEPTH = 10

type Props = Readonly<{
  valueSelector: ValueSelector
  name: string
  payload: FieldType
  depth?: number
  readonly?: boolean
  onSelect?: (valueSelector: ValueSelector) => void
}>

const Field: FC<Props> = ({ valueSelector, name, payload, depth = 1, readonly, onSelect }) => {
  const { t } = useTranslation(['app'])
  const isLastFieldHighlight = readonly
  const hasChildren = payload.type === Type.object && payload.properties
  const isHighlight = isLastFieldHighlight && !hasChildren
  if (depth > MAX_DEPTH + 1) return null
  return (
    <div>
      <Tooltip>
        <TooltipTrigger
          disabled={depth !== MAX_DEPTH + 1}
          render={
            <button
              type="button"
              disabled={readonly && depth !== MAX_DEPTH + 1}
              className={cn(
                'flex w-full items-center justify-between rounded-md border-0 bg-transparent p-0 pe-2 text-start outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
                !readonly && 'hover:bg-state-base-hover',
                (readonly || depth === MAX_DEPTH + 1) && 'cursor-default',
              )}
              onMouseDown={() => !readonly && onSelect?.([...valueSelector, name])}
              onClick={(e) => {
                if (!readonly && e.detail === 0) onSelect?.([...valueSelector, name])
              }}
            >
              <span className="flex grow items-stretch">
                <TreeIndentLine depth={depth} />
                {depth === MAX_DEPTH + 1 ? (
                  <RiMoreFill className="size-3 text-text-tertiary" aria-hidden />
                ) : (
                  <span
                    className={cn(
                      'block h-6 w-0 grow truncate system-sm-medium leading-6 text-text-secondary',
                      isHighlight && 'text-text-accent',
                    )}
                  >
                    {name}
                  </span>
                )}
              </span>
              {depth < MAX_DEPTH + 1 && (
                <span className="ms-2 shrink-0 system-xs-regular text-text-tertiary">
                  {getFieldType(payload)}
                </span>
              )}
            </button>
          }
        />
        <TooltipContent>{t(($) => $['structOutput.moreFillTip'], { ns: 'app' })}</TooltipContent>
      </Tooltip>

      {depth <= MAX_DEPTH && payload.type === Type.object && payload.properties && (
        <div>
          {Object.keys(payload.properties).map((propName) => (
            <Field
              key={propName}
              name={propName}
              payload={payload.properties?.[propName] as FieldType}
              depth={depth + 1}
              readonly={readonly}
              valueSelector={[...valueSelector, name]}
              onSelect={onSelect}
            />
          ))}
        </div>
      )}
    </div>
  )
}
export default React.memo(Field)
