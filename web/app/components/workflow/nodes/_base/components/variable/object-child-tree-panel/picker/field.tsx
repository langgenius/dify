import type { Field as FieldType } from '../../../../../llm/types'
import type { ValueSelector } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { Type } from '../../../../../llm/types'
import { getFieldType } from '../../../../../llm/utils'
import TreeIndentLine from '../tree-indent-line'

const MAX_DEPTH = 10

type Props = {
  valueSelector: ValueSelector
  name: string
  payload: FieldType
  depth?: number
  readonly?: boolean
  optionIdPrefix?: string
  activeKey?: string
  isFieldDisabled?: (valueSelector: ValueSelector, field: FieldType) => boolean
  onHighlight?: (key: string) => void
  onSelect?: (valueSelector: ValueSelector, field?: FieldType) => void
}

const Field = ({
  valueSelector,
  name,
  payload,
  depth = 1,
  readonly,
  optionIdPrefix,
  activeKey,
  isFieldDisabled,
  onHighlight,
  onSelect,
}: Props) => {
  const { t } = useTranslation(['app'])
  const isLastFieldHighlight = readonly
  const hasChildren = payload.type === Type.object && payload.properties
  const isHighlight = isLastFieldHighlight && !hasChildren
  const fieldSelector = [...valueSelector, name]
  const fieldKey = fieldSelector.join('.')
  const isDisabled = !readonly && Boolean(isFieldDisabled?.(fieldSelector, payload))
  const isControlledOption = Boolean(optionIdPrefix) && !readonly && depth <= MAX_DEPTH
  const optionId = isControlledOption ? `${optionIdPrefix}${fieldKey}` : undefined
  const isKeyboardActive = !readonly && !isDisabled && activeKey === fieldKey
  if (depth > MAX_DEPTH + 1) return null
  return (
    <div>
      <Tooltip>
        <TooltipTrigger
          disabled={depth !== MAX_DEPTH + 1}
          render={
            <button
              id={optionId}
              type="button"
              role={isControlledOption ? 'option' : undefined}
              tabIndex={isControlledOption ? -1 : undefined}
              aria-selected={isControlledOption ? isKeyboardActive : undefined}
              aria-disabled={isDisabled || undefined}
              disabled={readonly && depth !== MAX_DEPTH + 1}
              data-selected={isKeyboardActive ? 'true' : undefined}
              className={cn(
                'flex w-full items-center justify-between rounded-md border-0 bg-transparent p-0 pe-2 text-start outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
                !readonly && !isDisabled && 'hover:bg-state-base-hover',
                isKeyboardActive && 'bg-state-base-hover',
                isDisabled && 'cursor-not-allowed opacity-30',
                (readonly || depth === MAX_DEPTH + 1) && 'cursor-default',
              )}
              onMouseMove={() => !readonly && !isDisabled && onHighlight?.(fieldKey)}
              onMouseDown={(e) => {
                if (readonly) return
                e.preventDefault()
                onSelect?.(fieldSelector, payload)
              }}
              onClick={(e) => {
                if (!readonly && e.detail === 0) onSelect?.(fieldSelector, payload)
              }}
            >
              <span className="flex grow items-stretch">
                <TreeIndentLine depth={depth} />
                {depth === MAX_DEPTH + 1 ? (
                  <span aria-hidden="true" className="i-ri-more-fill size-3 text-text-tertiary" />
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
              optionIdPrefix={optionIdPrefix}
              activeKey={activeKey}
              isFieldDisabled={isFieldDisabled}
              onHighlight={onHighlight}
              valueSelector={fieldSelector}
              onSelect={onSelect}
            />
          ))}
        </div>
      )}
    </div>
  )
}
export default memo(Field)
