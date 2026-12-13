import type { ReactNode } from 'react'
import type {
  Condition,
  HandleAddSubVariableCondition,
  HandleRemoveCondition,
  handleRemoveSubVariableCondition,
  HandleToggleSubVariableConditionLogicalOperator,
  HandleUpdateCondition,
  HandleUpdateSubVariableCondition,
} from '../../types'
import type { ConditionWrapProps } from '../condition-wrap'
import type { VarKindType } from '@/app/components/workflow/nodes/_base/types'
import type { Node, NodeOutPutVar, ValueSelector, Var } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemText,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { produce } from 'immer'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { isNumberVarType } from '@/app/components/workflow/nodes/_base/components/variable/number-var-types'
import BoolValue from '@/app/components/workflow/panel/chat-variable-panel/components/bool-value'
import { VarType } from '@/app/components/workflow/types'
import { ComparisonOperator } from '../../types'
import ConditionNumberInput from '../condition-number-input'
import { FILE_TYPE_OPTIONS, SUB_VARIABLES, TRANSFER_METHOD } from './../../default'
import { comparisonOperatorNotRequireValue, getOperators } from './../../utils'
import ConditionInput from './condition-input'
import ConditionOperator from './condition-operator'
import ConditionVarSelector from './condition-var-selector'

const optionNameI18NPrefix = 'nodes.ifElse.optionName'

type ConditionItemProps = {
  className?: string
  disabled?: boolean
  conditionId: string // in isSubVariableKey it's the value of the parent condition's id
  condition: Condition // condition may the condition of case or condition of sub variable
  file?: { key: string }
  isSubVariableKey?: boolean
  isValueFieldShort?: boolean
  onRemoveCondition?: HandleRemoveCondition
  onUpdateCondition?: HandleUpdateCondition
  onAddSubVariableCondition?: HandleAddSubVariableCondition
  onRemoveSubVariableCondition?: handleRemoveSubVariableCondition
  onUpdateSubVariableCondition?: HandleUpdateSubVariableCondition
  onToggleSubVariableConditionLogicalOperator?: HandleToggleSubVariableConditionLogicalOperator
  nodeId: string
  availableNodes: Node[]
  numberVariables: NodeOutPutVar[]
  availableVars: NodeOutPutVar[]
  renderConditionWrap?: (props: ConditionWrapProps) => ReactNode
}
const ConditionItem = ({
  className,
  disabled,
  conditionId,
  condition,
  file,
  isSubVariableKey,
  isValueFieldShort,
  onRemoveCondition,
  onUpdateCondition,
  onAddSubVariableCondition,
  onRemoveSubVariableCondition,
  onUpdateSubVariableCondition,
  onToggleSubVariableConditionLogicalOperator,
  nodeId,
  availableNodes,
  numberVariables,
  availableVars,
  renderConditionWrap,
}: ConditionItemProps) => {
  const containmentOperators: readonly ComparisonOperator[] = [
    ComparisonOperator.contains,
    ComparisonOperator.notContains,
    ComparisonOperator.allOf,
  ]
  const membershipOperators: readonly ComparisonOperator[] = [
    ComparisonOperator.in,
    ComparisonOperator.notIn,
  ]

  const { t } = useTranslation(['common', 'workflow', 'workflowLogic'])

  const [isHovered, setIsHovered] = useState(false)
  const [open, setOpen] = useState(false)

  const doUpdateCondition = useCallback(
    (newCondition: Condition) => {
      if (isSubVariableKey) onUpdateSubVariableCondition?.(conditionId, condition.id, newCondition)
      else onUpdateCondition?.(condition.id, newCondition)
    },
    [condition, conditionId, isSubVariableKey, onUpdateCondition, onUpdateSubVariableCondition],
  )

  const canChooseOperator = useMemo(() => {
    if (disabled) return false

    if (isSubVariableKey) return !!condition.key

    return true
  }, [condition.key, disabled, isSubVariableKey])
  const handleUpdateConditionOperator = useCallback(
    (value: ComparisonOperator) => {
      const newCondition = {
        ...condition,
        comparison_operator: value,
      }
      doUpdateCondition(newCondition)
    },
    [condition, doUpdateCondition],
  )

  const handleUpdateConditionNumberVarType = useCallback(
    (numberVarType: VarKindType) => {
      const newCondition = {
        ...condition,
        numberVarType,
        value: '',
      }
      doUpdateCondition(newCondition)
    },
    [condition, doUpdateCondition],
  )

  const isSubVariable =
    condition.varType === VarType.arrayFile &&
    containmentOperators.includes(condition.comparison_operator!)
  const fileAttr = useMemo(() => {
    if (file) return file
    if (isSubVariableKey) {
      return {
        key: condition.key!,
      }
    }
    return undefined
  }, [condition.key, file, isSubVariableKey])

  const isArrayValue = fileAttr?.key === 'transfer_method' || fileAttr?.key === 'type'

  const handleUpdateConditionValue = useCallback(
    (value: string | boolean) => {
      if (
        value === condition.value ||
        (isArrayValue && value === (condition.value as string[])?.[0])
      )
        return
      const newCondition = {
        ...condition,
        value: isArrayValue ? [value as string] : value,
      }
      doUpdateCondition(newCondition)
    },
    [condition, doUpdateCondition, isArrayValue],
  )

  const isSelect =
    condition.comparison_operator && membershipOperators.includes(condition.comparison_operator)
  const selectOptions = useMemo<Array<{ name: string; value: string }>>(() => {
    if (isSelect) {
      if (fileAttr?.key === 'type' || condition.comparison_operator === ComparisonOperator.allOf) {
        return FILE_TYPE_OPTIONS.map((item) => ({
          name: t(($) => $[`${optionNameI18NPrefix}.${item.i18nKey}`], { ns: 'workflowLogic' }),
          value: item.value,
        }))
      }
      if (fileAttr?.key === 'transfer_method') {
        return TRANSFER_METHOD.map((item) => ({
          name: t(($) => $[`${optionNameI18NPrefix}.${item.i18nKey}`], { ns: 'workflowLogic' }),
          value: item.value,
        }))
      }
      return []
    }
    return []
  }, [condition.comparison_operator, fileAttr?.key, isSelect, t])

  const isNotInput = isSelect || isSubVariable

  const isSubVarSelect = isSubVariableKey
  const subVarOptions = SUB_VARIABLES.map((item) => ({
    name: item,
    value: item,
  }))
  const selectedSubVarOption = subVarOptions.find((item) => item.value === condition.key) ?? null

  const handleSubVarKeyChange = useCallback(
    (key: string) => {
      const newCondition = produce(condition, (draft) => {
        draft.key = key
        if (key === 'size') draft.varType = VarType.number
        else draft.varType = VarType.string

        draft.value = ''
        draft.comparison_operator = getOperators(undefined, { key })[0]
      })

      onUpdateSubVariableCondition?.(conditionId, condition.id, newCondition)
    },
    [condition, conditionId, onUpdateSubVariableCondition],
  )

  const doRemoveCondition = useCallback(() => {
    if (isSubVariableKey) onRemoveSubVariableCondition?.(conditionId, condition.id)
    else onRemoveCondition?.(condition.id)
  }, [condition, conditionId, isSubVariableKey, onRemoveCondition, onRemoveSubVariableCondition])

  const handleVarChange = useCallback(
    (valueSelector: ValueSelector, varItem: Var) => {
      const newCondition = produce(condition, (draft) => {
        draft.variable_selector = valueSelector
        draft.varType = varItem.type
        draft.value = varItem.type === VarType.boolean ? false : ''
        draft.comparison_operator = getOperators(varItem.type)[0]
        delete draft.key
        delete draft.sub_variable_condition
        delete draft.numberVarType
      })
      doUpdateCondition(newCondition)
      setOpen(false)
    },
    [condition, doUpdateCondition],
  )
  const selectedSelectValue = isArrayValue
    ? (condition.value as string[])?.[0]
    : (condition.value as string)
  const selectedSelectOption =
    selectOptions.find((item) => item.value === selectedSelectValue) ?? null

  return (
    <div className={cn('mb-1 flex last-of-type:mb-0', className)}>
      <div
        className={cn(
          'grow rounded-lg bg-components-input-bg-normal',
          isHovered && 'bg-state-destructive-hover',
        )}
      >
        <div className="flex items-center p-1">
          <div className="w-0 grow">
            {isSubVarSelect ? (
              <Select
                value={selectedSubVarOption?.value ?? null}
                onValueChange={(value) => value && handleSubVarKeyChange(value)}
              >
                <SelectTrigger
                  render={<div />}
                  nativeButton={false}
                  className="h-6 bg-transparent p-0 hover:bg-transparent focus-visible:bg-transparent"
                >
                  <SelectValue
                    className={
                      selectedSubVarOption
                        ? 'flex cursor-pointer justify-start overflow-visible text-clip'
                        : 'text-start system-sm-regular text-components-input-text-placeholder'
                    }
                  >
                    {selectedSubVarOption ? (
                      <span className="inline-flex h-6 max-w-full items-center rounded-md border-[0.5px] border-components-panel-border-subtle bg-components-badge-white-to-dark px-1.5 text-text-accent shadow-xs">
                        <span
                          aria-hidden
                          className="i-custom-vender-solid-development-variable-02 size-3.5 shrink-0 text-text-accent"
                        />
                        <span className="ms-0.5 truncate system-xs-medium">
                          {selectedSubVarOption.name}
                        </span>
                      </span>
                    ) : (
                      t(($) => $['placeholder.select'], { ns: 'common' })
                    )}
                  </SelectValue>
                </SelectTrigger>
                <SelectPortal>
                  <SelectPositioner>
                    <SelectPopup className="w-41.25">
                      <SelectList className="max-h-none p-1">
                        {subVarOptions.map((option) => (
                          <SelectItem
                            key={option.value}
                            value={option.value}
                            className="h-8 py-0 ps-1 pe-5"
                          >
                            <div className="flex h-6 items-center justify-between">
                              <div className="flex h-full items-center">
                                <span
                                  aria-hidden
                                  className="me-1.25 i-custom-vender-solid-development-variable-02 h-3.5 w-3.5 text-text-accent"
                                />
                                <SelectItemText className="me-0 system-sm-medium text-text-secondary">
                                  {option.name}
                                </SelectItemText>
                              </div>
                            </div>
                          </SelectItem>
                        ))}
                      </SelectList>
                    </SelectPopup>
                  </SelectPositioner>
                </SelectPortal>
              </Select>
            ) : (
              <ConditionVarSelector
                open={open}
                onOpenChange={setOpen}
                valueSelector={condition.variable_selector || []}
                varType={condition.varType}
                availableNodes={availableNodes}
                nodesOutputVars={availableVars}
                onChange={handleVarChange}
              />
            )}
          </div>
          <div className="mx-1 h-3 w-px bg-divider-regular"></div>
          <ConditionOperator
            disabled={!canChooseOperator}
            varType={condition.varType}
            value={condition.comparison_operator}
            onSelect={handleUpdateConditionOperator}
            file={fileAttr}
          />
        </div>
        {!comparisonOperatorNotRequireValue(condition.comparison_operator) &&
          !isNotInput &&
          !isNumberVarType(condition.varType) &&
          condition.varType !== VarType.boolean && (
            <div className="max-h-25 overflow-y-auto border-t border-t-divider-subtle px-2 py-1">
              <ConditionInput
                disabled={disabled}
                value={condition.value as string}
                onChange={handleUpdateConditionValue}
                availableNodes={availableNodes}
              />
            </div>
          )}
        {!comparisonOperatorNotRequireValue(condition.comparison_operator) &&
          condition.varType === VarType.boolean && (
            <div className="p-1">
              <BoolValue
                value={condition.value === true || condition.value === 'true'}
                onChange={handleUpdateConditionValue}
              />
            </div>
          )}
        {!comparisonOperatorNotRequireValue(condition.comparison_operator) &&
          !isNotInput &&
          isNumberVarType(condition.varType) && (
            <div className="border-t border-t-divider-subtle px-2 py-1 pt-0.75">
              <ConditionNumberInput
                numberVarType={condition.numberVarType}
                onNumberVarTypeChange={handleUpdateConditionNumberVarType}
                value={condition.value as string}
                onValueChange={handleUpdateConditionValue}
                variables={numberVariables}
                isShort={isValueFieldShort}
                unit={fileAttr?.key === 'size' ? 'Byte' : undefined}
              />
            </div>
          )}
        {!comparisonOperatorNotRequireValue(condition.comparison_operator) && isSelect && (
          <div className="border-t border-t-divider-subtle">
            <Select
              value={selectedSelectOption?.value ?? null}
              onValueChange={(value) => value && handleUpdateConditionValue(value)}
            >
              <SelectTrigger className="rounded-t-none ps-2 text-xs hover:bg-components-input-bg-normal focus-visible:bg-components-input-bg-normal">
                <SelectValue>
                  {selectedSelectOption?.name ??
                    t(($) => $['placeholder.select'], { ns: 'common' })}
                </SelectValue>
                <SelectIcon />
              </SelectTrigger>
              <SelectContent>
                {selectOptions.map((option) => (
                  <SelectItem key={option.value} value={option.value} className="text-xs">
                    <SelectItemText>{option.name}</SelectItemText>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        )}
        {!comparisonOperatorNotRequireValue(condition.comparison_operator) && isSubVariable && (
          <div className="p-1">
            {renderConditionWrap?.({
              isSubVariable: true,
              conditions: condition.sub_variable_condition?.conditions || [],
              logicalOperator: condition.sub_variable_condition?.logical_operator,
              conditionId,
              readOnly: !!disabled,
              handleAddSubVariableCondition: onAddSubVariableCondition,
              handleRemoveSubVariableCondition: onRemoveSubVariableCondition,
              handleUpdateSubVariableCondition: onUpdateSubVariableCondition,
              handleToggleSubVariableConditionLogicalOperator:
                onToggleSubVariableConditionLogicalOperator,
              nodeId,
              availableNodes,
              availableVars,
            })}
          </div>
        )}
      </div>
      <button
        type="button"
        aria-label={t(($) => $['operation.delete'], { ns: 'common' })}
        className="ms-1 mt-1 flex size-6 shrink-0 items-center justify-center rounded-lg text-text-tertiary hover:bg-state-destructive-hover hover:text-text-destructive focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        onMouseEnter={() => setIsHovered(true)}
        onMouseLeave={() => setIsHovered(false)}
        onClick={doRemoveCondition}
      >
        <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
      </button>
    </div>
  )
}

export default ConditionItem
