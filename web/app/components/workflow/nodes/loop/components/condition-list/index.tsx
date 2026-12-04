import type { ReactNode } from 'react'
import type {
  Condition,
  HandleAddSubVariableCondition,
  HandleRemoveCondition,
  handleRemoveSubVariableCondition,
  HandleToggleConditionLogicalOperator,
  HandleToggleSubVariableConditionLogicalOperator,
  HandleUpdateCondition,
  HandleUpdateSubVariableCondition,
} from '../../types'
import type { ConditionWrapProps } from '../condition-wrap'
import type { Node, NodeOutPutVar } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { RiLoopLeftLine } from '@remixicon/react'
import { useCallback, useMemo } from 'react'
import { LogicalOperator } from '../../types'
import ConditionItem from './condition-item'

type ConditionListProps = {
  isSubVariable?: boolean
  disabled?: boolean
  conditionId?: string
  conditions: Condition[]
  logicalOperator?: LogicalOperator
  onRemoveCondition?: HandleRemoveCondition
  onUpdateCondition?: HandleUpdateCondition
  onToggleConditionLogicalOperator?: HandleToggleConditionLogicalOperator
  nodeId: string
  availableNodes: Node[]
  numberVariables: NodeOutPutVar[]
  onAddSubVariableCondition?: HandleAddSubVariableCondition
  onRemoveSubVariableCondition?: handleRemoveSubVariableCondition
  onUpdateSubVariableCondition?: HandleUpdateSubVariableCondition
  onToggleSubVariableConditionLogicalOperator?: HandleToggleSubVariableConditionLogicalOperator
  availableVars: NodeOutPutVar[]
  renderConditionWrap?: (props: ConditionWrapProps) => ReactNode
}
const ConditionList = ({
  isSubVariable,
  disabled,
  conditionId,
  conditions,
  logicalOperator,
  onUpdateCondition,
  onRemoveCondition,
  onToggleConditionLogicalOperator,
  onAddSubVariableCondition,
  onRemoveSubVariableCondition,
  onUpdateSubVariableCondition,
  onToggleSubVariableConditionLogicalOperator,
  nodeId,
  availableNodes,
  numberVariables,
  availableVars,
  renderConditionWrap,
}: ConditionListProps) => {
  const doToggleConditionLogicalOperator = useCallback(
    (conditionId?: string) => {
      if (isSubVariable && conditionId) onToggleSubVariableConditionLogicalOperator?.(conditionId)
      else onToggleConditionLogicalOperator?.()
    },
    [isSubVariable, onToggleConditionLogicalOperator, onToggleSubVariableConditionLogicalOperator],
  )

  const isValueFieldShort = useMemo(() => {
    if (isSubVariable && conditions.length > 1) return true

    return false
  }, [conditions.length, isSubVariable])
  const conditionItemClassName = useMemo(() => {
    if (!isSubVariable) return ''
    if (conditions.length < 2) return ''
    return logicalOperator === LogicalOperator.and ? 'pl-[51px]' : 'pl-[42px]'
  }, [conditions.length, isSubVariable, logicalOperator])

  return (
    <div className={cn('relative', conditions.length > 1 && !isSubVariable && 'ps-15')}>
      {conditions.length > 1 && (
        <div
          className={cn(
            'absolute inset-s-0 top-0 bottom-0 w-15',
            isSubVariable && logicalOperator === LogicalOperator.and && '-inset-s-2.5',
            isSubVariable && logicalOperator === LogicalOperator.or && '-inset-s-4.5',
          )}
        >
          <div className="absolute inset-s-11.5 top-4 bottom-4 w-2.5 rounded-s-lg border border-e-0 border-divider-deep"></div>
          <div className="absolute inset-e-0 top-1/2 h-7.25 w-4 -translate-y-1/2 bg-components-panel-bg"></div>
          <button
            type="button"
            className="absolute inset-e-1 top-1/2 flex h-5.25 -translate-y-1/2 items-center rounded-md border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg px-1 text-2xs font-semibold text-text-accent-secondary shadow-xs select-none focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            onClick={() => doToggleConditionLogicalOperator(conditionId)}
          >
            {!!logicalOperator && logicalOperator.toUpperCase()}
            <RiLoopLeftLine className="ms-0.5 size-3" aria-hidden />
          </button>
        </div>
      )}
      {conditions.map((condition) => (
        <ConditionItem
          key={condition.id}
          className={conditionItemClassName}
          disabled={disabled}
          conditionId={isSubVariable ? conditionId! : condition.id}
          condition={condition}
          isValueFieldShort={isValueFieldShort}
          onUpdateCondition={onUpdateCondition}
          onRemoveCondition={onRemoveCondition}
          onAddSubVariableCondition={onAddSubVariableCondition}
          onRemoveSubVariableCondition={onRemoveSubVariableCondition}
          onUpdateSubVariableCondition={onUpdateSubVariableCondition}
          onToggleSubVariableConditionLogicalOperator={onToggleSubVariableConditionLogicalOperator}
          nodeId={nodeId}
          availableNodes={availableNodes}
          numberVariables={numberVariables}
          isSubVariableKey={isSubVariable}
          availableVars={availableVars}
          renderConditionWrap={renderConditionWrap}
        />
      ))}
    </div>
  )
}

export default ConditionList
