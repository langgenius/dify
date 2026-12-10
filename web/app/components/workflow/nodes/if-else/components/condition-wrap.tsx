'use client'
import type { Node, NodeOutPutVar, Var } from '../../../types'
import type {
  CaseItem,
  HandleAddCondition,
  HandleAddSubVariableCondition,
  HandleRemoveCondition,
  handleRemoveSubVariableCondition,
  HandleToggleConditionLogicalOperator,
  HandleToggleSubVariableConditionLogicalOperator,
  HandleUpdateCondition,
  HandleUpdateSubVariableCondition,
} from '../types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Select,
  SelectItem,
  SelectItemText,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
} from '@langgenius/dify-ui/select'
import { noop } from 'es-toolkit/function'
import { memo, useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ReactSortable } from 'react-sortablejs'
import { useKeyboardSortable } from '@/app/components/base/keyboard-sortable/use-keyboard-sortable'
import { VarType } from '../../../types'
import { SUB_VARIABLES } from '../../constants'
import { useGetAvailableVars } from '../../variable-assigner/hooks'
import ConditionAdd from './condition-add'
import ConditionList from './condition-list'

type Props = {
  isSubVariable?: boolean
  caseId?: string
  conditionId?: string
  cases: CaseItem[]
  readOnly: boolean
  handleSortCase?: (sortedCases: (CaseItem & { id: string })[]) => void
  handleRemoveCase?: (caseId: string) => void
  handleAddCondition?: HandleAddCondition
  handleRemoveCondition?: HandleRemoveCondition
  handleUpdateCondition?: HandleUpdateCondition
  handleToggleConditionLogicalOperator?: HandleToggleConditionLogicalOperator
  handleAddSubVariableCondition?: HandleAddSubVariableCondition
  handleRemoveSubVariableCondition?: handleRemoveSubVariableCondition
  handleUpdateSubVariableCondition?: HandleUpdateSubVariableCondition
  handleToggleSubVariableConditionLogicalOperator?: HandleToggleSubVariableConditionLogicalOperator
  nodeId: string
  nodesOutputVars: NodeOutPutVar[]
  availableNodes: Node[]
  varsIsVarFileAttribute?: Record<string, boolean>
  filterVar: (varPayload: Var) => boolean
}

const EMPTY_CASES: CaseItem[] = []
const EMPTY_NODE_OUTPUT_VARS: NodeOutPutVar[] = []
const EMPTY_NODES: Node[] = []
const EMPTY_VAR_FILE_ATTRIBUTES: Record<string, boolean> = {}
const acceptAllVars: (varPayload: Var) => boolean = () => true

export type ConditionWrapProps = Props

const ConditionWrap = ({
  isSubVariable,
  caseId,
  conditionId,
  nodeId: id = '',
  cases = EMPTY_CASES,
  readOnly,
  handleSortCase = noop,
  handleRemoveCase,
  handleUpdateCondition,
  handleAddCondition,
  handleRemoveCondition,
  handleToggleConditionLogicalOperator,
  handleAddSubVariableCondition,
  handleRemoveSubVariableCondition,
  handleUpdateSubVariableCondition,
  handleToggleSubVariableConditionLogicalOperator,
  nodesOutputVars = EMPTY_NODE_OUTPUT_VARS,
  availableNodes = EMPTY_NODES,
  varsIsVarFileAttribute = EMPTY_VAR_FILE_ATTRIBUTES,
  filterVar = acceptAllVars,
}: Props) => {
  const { t } = useTranslation(['common', 'workflowLogic'])

  const getAvailableVars = useGetAvailableVars()

  const [willDeleteCaseId, setWillDeleteCaseId] = useState('')
  const keyboardSort = useKeyboardSortable({
    items: cases,
    onChange: (items) => handleSortCase(items.map((item) => ({ ...item, id: item.case_id }))),
    disabled: readOnly || isSubVariable,
  })
  const sortableCases = useMemo(
    () => keyboardSort.items.map((item) => ({ ...item, id: item.case_id })),
    [keyboardSort.items],
  )
  const casesLength = cases.length

  const filterNumberVar = useCallback((varPayload: Var) => {
    return varPayload.type === VarType.number
  }, [])

  const subVarOptions = SUB_VARIABLES.map((item) => ({
    name: item,
    value: item,
  }))

  return (
    <>
      {keyboardSort.announcement}
      <ReactSortable
        list={sortableCases}
        setList={(items) => {
          if (
            !keyboardSort.isSorting &&
            items.some((item, index) => item.id !== sortableCases[index]?.id)
          )
            handleSortCase(items)
        }}
        handle=".handle"
        ghostClass="bg-components-panel-bg"
        animation={150}
        disabled={readOnly || isSubVariable || keyboardSort.isSorting}
      >
        {keyboardSort.items.map((item, index) => (
          <div key={item.case_id}>
            <div
              className={cn(
                'group relative rounded-[10px] bg-components-panel-bg',
                willDeleteCaseId === item.case_id && 'bg-state-destructive-hover',
                !isSubVariable && 'min-h-10 px-3 py-1',
                isSubVariable && 'px-1 py-2',
              )}
            >
              {!isSubVariable && (
                <>
                  {!readOnly && casesLength > 1 && (
                    <IconButton
                      {...keyboardSort.getHandleProps(index)}
                      className="handle pointer-events-none absolute -inset-s-2 top-1 z-10 opacity-0 group-hover:pointer-events-auto group-hover:opacity-100 focus:pointer-events-auto focus:opacity-100 aria-pressed:pointer-events-auto aria-pressed:opacity-100"
                    >
                      <span aria-hidden="true" className="i-ri-draggable size-3" />
                    </IconButton>
                  )}
                  <div
                    className={cn(
                      'absolute inset-s-4 text-[13px] leading-4 font-semibold text-text-secondary',
                      casesLength === 1 ? 'top-2.5' : 'top-1',
                    )}
                  >
                    {index === 0 ? 'IF' : 'ELIF'}
                    {casesLength > 1 && (
                      <div className="text-2xs font-medium text-text-tertiary">
                        CASE
                        {index + 1}
                      </div>
                    )}
                  </div>
                </>
              )}

              {!!item.conditions.length && (
                <div className="mb-2">
                  <ConditionList
                    disabled={readOnly}
                    caseItem={item}
                    caseId={isSubVariable ? caseId! : item.case_id}
                    conditionId={conditionId}
                    onUpdateCondition={handleUpdateCondition}
                    onRemoveCondition={handleRemoveCondition}
                    onToggleConditionLogicalOperator={handleToggleConditionLogicalOperator}
                    nodeId={id}
                    nodesOutputVars={nodesOutputVars}
                    availableNodes={availableNodes}
                    filterVar={filterVar}
                    numberVariables={getAvailableVars(id, '', filterNumberVar)}
                    varsIsVarFileAttribute={varsIsVarFileAttribute}
                    onAddSubVariableCondition={handleAddSubVariableCondition}
                    onRemoveSubVariableCondition={handleRemoveSubVariableCondition}
                    onUpdateSubVariableCondition={handleUpdateSubVariableCondition}
                    onToggleSubVariableConditionLogicalOperator={
                      handleToggleSubVariableConditionLogicalOperator
                    }
                    isSubVariable={isSubVariable}
                    renderConditionWrap={renderConditionWrap}
                  />
                </div>
              )}

              <div
                className={cn(
                  'flex items-center justify-between pe-7.5',
                  !item.conditions.length && !isSubVariable && 'mt-1',
                  !item.conditions.length && isSubVariable && 'mt-2',
                  !isSubVariable && 'ps-15',
                )}
              >
                {isSubVariable ? (
                  <Select
                    value={null}
                    disabled={readOnly}
                    onValueChange={(value) =>
                      value && handleAddSubVariableCondition?.(caseId!, conditionId!, value)
                    }
                  >
                    <SelectTrigger
                      render={<div />}
                      nativeButton={false}
                      className="border-0 bg-transparent p-0 hover:bg-transparent focus-visible:bg-transparent [&>*:last-child]:hidden"
                    >
                      <Button size="small" disabled={readOnly}>
                        <span aria-hidden="true" className="i-ri-add-line size-3.5" />
                        {t(($) => $['nodes.ifElse.addSubVariable'], { ns: 'workflowLogic' })}
                      </Button>
                    </SelectTrigger>
                    <SelectPortal>
                      <SelectPositioner>
                        <SelectPopup className="w-41.25">
                          <SelectList className="max-h-none p-1">
                            {subVarOptions.map((option) => (
                              <SelectItem key={option.value} value={option.value}>
                                <SelectItemText>{option.name}</SelectItemText>
                              </SelectItem>
                            ))}
                          </SelectList>
                        </SelectPopup>
                      </SelectPositioner>
                    </SelectPortal>
                  </Select>
                ) : (
                  <ConditionAdd
                    disabled={readOnly}
                    caseId={item.case_id}
                    variables={getAvailableVars(id, '', filterVar)}
                    onSelectVariable={handleAddCondition!}
                  />
                )}

                {((index === 0 && casesLength > 1) || index > 0) && (
                  <Button
                    className="hover:bg-components-button-destructive-ghost-bg-hover hover:text-components-button-destructive-ghost-text"
                    size="small"
                    variant="ghost"
                    disabled={readOnly}
                    onClick={() => handleRemoveCase?.(item.case_id)}
                    onMouseEnter={() => setWillDeleteCaseId(item.case_id)}
                    onMouseLeave={() => setWillDeleteCaseId('')}
                  >
                    <span aria-hidden="true" className="i-ri-delete-bin-line size-3.5" />
                    {t(($) => $['operation.remove'], { ns: 'common' })}
                  </Button>
                )}
              </div>
            </div>
            {!isSubVariable && <div className="mx-3 my-2 h-px bg-divider-subtle"></div>}
          </div>
        ))}
      </ReactSortable>
      {isSubVariable && casesLength === 0 && (
        <Button
          size="small"
          disabled={readOnly}
          onClick={() => handleAddSubVariableCondition?.(caseId!, conditionId!)}
        >
          <span aria-hidden="true" className="i-ri-add-line size-3.5" />
          {t(($) => $['nodes.ifElse.addSubVariable'], { ns: 'workflowLogic' })}
        </Button>
      )}
    </>
  )
}
const MemoConditionWrap = memo(ConditionWrap)

function renderConditionWrap(props: ConditionWrapProps) {
  return <MemoConditionWrap {...props} />
}

export default MemoConditionWrap
