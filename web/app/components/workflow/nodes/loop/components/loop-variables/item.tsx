import type { ChangeEvent } from 'react'
import type {
  LoopVariable,
  LoopVariablesComponentShape,
} from '@/app/components/workflow/nodes/loop/types'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Input } from '@langgenius/dify-ui/input'
import { useCallback, useLayoutEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { ValueType, VarType } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { checkKeys, replaceSpaceWithUnderscoreInVarNameInput } from '@/utils/var'
import FormItem from './form-item'
import InputModeSelect from './input-mode-selec'
import VariableTypeSelect from './variable-type-select'

// The same empty value each field reports when cleared, never `undefined`: the draft is synced
// as JSON, which drops undefined keys, and the backend requires `value` on every loop variable.
const getDefaultValue = (varType: VarType, valueType: ValueType) => {
  if (valueType === ValueType.variable) return []
  switch (varType) {
    case VarType.boolean:
      return false
    case VarType.arrayBoolean:
      return [false]
    default:
      return ''
  }
}

type ItemProps = {
  item: LoopVariable
} & LoopVariablesComponentShape
const Item = ({ nodeId, item, handleRemoveLoopVariable, handleUpdateLoopVariable }: ItemProps) => {
  const { t } = useTranslation(['appDebug', 'common', 'workflow', 'workflowLogic'])
  const variableNameLabel = t(($) => $['nodes.loop.variableName'], { ns: 'workflowLogic' })
  const nameInputRef = useRef<HTMLInputElement>(null)
  const shouldAutoFocusRef = useRef(!item.label)

  useLayoutEffect(() => {
    if (shouldAutoFocusRef.current) nameInputRef.current?.focus()
  }, [])

  const checkVariableName = useCallback(
    (value: string) => {
      const { isValid, errorMessageKey } = checkKeys([value], false)
      if (!isValid) {
        toast.error(
          t(($) => $[`varKeyError.${errorMessageKey}`], {
            ns: 'appDebug',
            key: t(($) => $['env.modal.name'], { ns: 'workflow' }),
          }),
        )
        return false
      }
      return true
    },
    [t],
  )
  const handleUpdateItemLabel = useCallback(
    (e: ChangeEvent<HTMLInputElement>) => {
      replaceSpaceWithUnderscoreInVarNameInput(e.target)
      if (!!e.target.value && !checkVariableName(e.target.value)) return
      handleUpdateLoopVariable(item.id, { label: e.target.value })
    },
    [item.id, handleUpdateLoopVariable, checkVariableName],
  )

  const handleUpdateItemVarType = useCallback(
    (value: VarType) => {
      handleUpdateLoopVariable(item.id, {
        var_type: value,
        value: getDefaultValue(value, item.value_type),
      })
    },
    [item.id, item.value_type, handleUpdateLoopVariable],
  )

  const handleUpdateItemValueType = useCallback(
    (value: ValueType) => {
      handleUpdateLoopVariable(item.id, {
        value_type: value,
        value: getDefaultValue(item.var_type, value),
      })
    },
    [item.id, item.var_type, handleUpdateLoopVariable],
  )

  const handleUpdateItemValue = useCallback(
    (value: unknown) => {
      handleUpdateLoopVariable(item.id, { value })
    },
    [item.id, handleUpdateLoopVariable],
  )

  return (
    <div className="mb-4 flex last-of-type:mb-0">
      <div className="w-0 grow">
        <div className="mb-1 grid grid-cols-3 gap-1">
          <Input
            ref={nameInputRef}
            aria-label={variableNameLabel}
            value={item.label}
            onChange={handleUpdateItemLabel}
            onBlur={(e) => checkVariableName(e.target.value)}
            placeholder={variableNameLabel}
          />
          <VariableTypeSelect value={item.var_type} onChange={handleUpdateItemVarType} />
          <InputModeSelect value={item.value_type} onChange={handleUpdateItemValueType} />
        </div>
        <div>
          <FormItem nodeId={nodeId} item={item} onChange={handleUpdateItemValue} />
        </div>
      </div>
      <IconButton
        aria-label={t(($) => $['operation.remove'], { ns: 'common' })}
        className="shrink-0"
        size="lg"
        onClick={() => handleRemoveLoopVariable(item.id)}
      >
        <span aria-hidden="true" className="i-ri-delete-bin-line size-4 text-text-tertiary" />
      </IconButton>
    </div>
  )
}

export default Item
