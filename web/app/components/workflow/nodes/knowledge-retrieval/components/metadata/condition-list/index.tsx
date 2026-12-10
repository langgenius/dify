import type { MetadataShape } from '@/app/components/workflow/nodes/knowledge-retrieval/types'
import { cn } from '@langgenius/dify-ui/cn'
import { LogicalOperator } from '@/app/components/workflow/nodes/knowledge-retrieval/types'
import ConditionItem from './condition-item'

type ConditionListProps = {
  disabled?: boolean
} & Omit<MetadataShape, 'handleAddCondition'>

const EMPTY_METADATA_LIST: NonNullable<MetadataShape['metadataList']> = []
const DEFAULT_METADATA_FILTERING_CONDITIONS: NonNullable<
  MetadataShape['metadataFilteringConditions']
> = {
  conditions: [],
  logical_operator: LogicalOperator.and,
}

const ConditionList = ({
  disabled,
  metadataList = EMPTY_METADATA_LIST,
  metadataFilteringConditions = DEFAULT_METADATA_FILTERING_CONDITIONS,
  handleRemoveCondition,
  handleToggleConditionLogicalOperator,
  handleUpdateCondition,
  availableStringVars,
  availableStringNodesWithParent,
  availableNumberVars,
  availableNumberNodesWithParent,
  isCommonVariable,
  availableCommonNumberVars,
  availableCommonStringVars,
}: ConditionListProps) => {
  const { conditions, logical_operator } = metadataFilteringConditions

  return (
    <div className={cn('relative')}>
      {conditions.length > 1 && (
        <div className={cn('absolute inset-s-0 top-0 bottom-0 w-11')}>
          <div className="absolute inset-e-1 top-4 bottom-4 w-2.5 rounded-s-lg border border-e-0 border-divider-deep"></div>
          <div className="absolute inset-e-0 top-1/2 h-7.25 w-4 -translate-y-1/2 bg-components-panel-bg"></div>
          <button
            type="button"
            className="absolute inset-e-1 top-1/2 flex h-5.25 -translate-y-1/2 items-center rounded-md border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg px-1 text-2xs font-semibold text-text-accent-secondary shadow-xs select-none focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            onClick={() => handleToggleConditionLogicalOperator()}
          >
            {logical_operator.toUpperCase()}
            <span aria-hidden="true" className="ms-0.5 i-ri-loop-left-line size-3" />
          </button>
        </div>
      )}
      <div className={cn(conditions.length > 1 && 'ps-11')}>
        {conditions.map((condition) => (
          <ConditionItem
            key={`${condition.id}`}
            disabled={disabled}
            condition={condition}
            onUpdateCondition={handleUpdateCondition}
            onRemoveCondition={handleRemoveCondition}
            metadataList={metadataList}
            availableStringVars={availableStringVars}
            availableStringNodesWithParent={availableStringNodesWithParent}
            availableNumberVars={availableNumberVars}
            availableNumberNodesWithParent={availableNumberNodesWithParent}
            isCommonVariable={isCommonVariable}
            availableCommonStringVars={availableCommonStringVars}
            availableCommonNumberVars={availableCommonNumberVars}
          />
        ))}
      </div>
    </div>
  )
}

export default ConditionList
