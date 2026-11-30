import type {
  ComparisonOperator,
  MetadataFilteringVariableType,
} from '@/app/components/workflow/nodes/knowledge-retrieval/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { RiArrowDownSLine } from '@remixicon/react'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getOperators, isComparisonOperatorNeedTranslate } from './utils'

const i18nPrefix = 'nodes.ifElse'

type ConditionOperatorProps = {
  className?: string
  disabled?: boolean
  variableType: MetadataFilteringVariableType
  value?: string
  onSelect: (value: ComparisonOperator) => void
}
const ConditionOperator = ({
  className,
  disabled,
  variableType,
  value,
  onSelect,
}: ConditionOperatorProps) => {
  const { t } = useTranslation(['workflow', 'workflowLogic'])
  const [open, setOpen] = useState(false)

  const options = useMemo(() => {
    return getOperators(variableType).map((o) => {
      return {
        label: isComparisonOperatorNeedTranslate(o)
          ? t(($) => $[`${i18nPrefix}.comparisonOperator.${o}`], { ns: 'workflowLogic' })
          : o,
        value: o,
      }
    })
  }, [t, variableType])
  const selectedOption = options.find((o) =>
    Array.isArray(value) ? o.value === value[0] : o.value === value,
  )
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        render={
          <Button
            className={cn('shrink-0', !selectedOption && 'opacity-50', className)}
            size="small"
            variant="ghost"
            disabled={disabled}
          >
            {selectedOption
              ? selectedOption.label
              : t(($) => $[`${i18nPrefix}.select`], { ns: 'workflowLogic' })}
            <RiArrowDownSLine className="size-3.5" />
          </Button>
        }
      />
      <PopoverContent
        align="end"
        sideOffset={4}
        className="border-none bg-transparent p-0 shadow-none backdrop-blur-none"
      >
        <div className="rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-1 shadow-lg">
          {options.map((option) => (
            <button
              type="button"
              key={option.value}
              className="flex h-7 w-full items-center rounded-lg px-3 py-1.5 text-start text-[13px] font-medium text-text-secondary hover:bg-state-base-hover focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden"
              onClick={() => {
                onSelect(option.value)
                setOpen(false)
              }}
            >
              {option.label}
            </button>
          ))}
        </div>
      </PopoverContent>
    </Popover>
  )
}

export default ConditionOperator
