import type {
  ComparisonOperator,
  MetadataFilteringVariableType,
} from '@/app/components/workflow/nodes/knowledge-retrieval/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Menu,
  MenuContent,
  MenuRadioGroup,
  MenuRadioItem,
  MenuRadioItemIndicator,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { useMemo } from 'react'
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
    <Menu>
      <MenuTrigger
        disabled={disabled}
        render={
          <Button
            className={cn('shrink-0', !selectedOption && 'opacity-50', className)}
            size="small"
            variant="ghost"
          />
        }
      >
        {selectedOption
          ? selectedOption.label
          : t(($) => $[`${i18nPrefix}.select`], { ns: 'workflowLogic' })}
        <span aria-hidden className="i-ri-arrow-down-s-line size-3.5" />
      </MenuTrigger>
      <MenuContent align="end" sideOffset={4}>
        <MenuRadioGroup<ComparisonOperator>
          value={selectedOption?.value}
          onValueChange={(nextValue) => onSelect(nextValue)}
        >
          {options.map((option) => (
            <MenuRadioItem key={option.value} value={option.value} closeOnClick>
              <span className="grow">{option.label}</span>
              <MenuRadioItemIndicator />
            </MenuRadioItem>
          ))}
        </MenuRadioGroup>
      </MenuContent>
    </Menu>
  )
}

export default ConditionOperator
