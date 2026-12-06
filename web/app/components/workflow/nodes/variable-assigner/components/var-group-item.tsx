'use client'
import type { ChangeEvent, FC } from 'react'
import type { VarGroupItem as VarGroupItemType } from '../types'
import type { NodeOutPutVar, ValueSelector, Var } from '@/app/components/workflow/types'
import { RiDeleteBinLine } from '@remixicon/react'
import { produce } from 'immer'
import * as React from 'react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import Field from '@/app/components/workflow/nodes/_base/components/field'
import { VarKindType } from '@/app/components/workflow/nodes/_base/types'
import { VarType } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { checkKeys, replaceSpaceWithUnderscoreInVarNameInput } from '@/utils/var'
import VarReferencePicker from '../../_base/components/variable/var-reference-picker'
import VarList from '../components/var-list'

const i18nPrefix = 'nodes.variableAssigner'

type Payload = VarGroupItemType & {
  group_name?: string
}

type Props = Readonly<{
  readOnly: boolean
  nodeId: string
  payload: Payload
  onChange: (newPayload: Payload) => void
  groupEnabled: boolean
  onGroupNameChange?: (value: string) => void
  canRemove?: boolean
  onRemove?: () => void
  availableVars: NodeOutPutVar[]
}>

const VarGroupItem: FC<Props> = ({
  readOnly,
  nodeId,
  payload,
  onChange,
  groupEnabled,
  onGroupNameChange,
  canRemove,
  onRemove,
  availableVars,
}) => {
  const { t } = useTranslation(['appDebug', 'workflow', 'common'])

  const handleAddVariable = useCallback(
    (value: ValueSelector | string, _varKindType: VarKindType, varInfo?: Var) => {
      const chosenVariables = payload.variables
      if (chosenVariables.some((item) => item.join('.') === (value as ValueSelector).join('.')))
        return

      const newPayload = produce(payload, (draft: Payload) => {
        draft.variables.push(value as ValueSelector)
        if (varInfo && varInfo.type !== VarType.any) draft.output_type = varInfo.type
      })
      onChange(newPayload)
    },
    [onChange, payload],
  )

  const handleListChange = useCallback(
    (newList: ValueSelector[], changedItem?: ValueSelector) => {
      if (changedItem) {
        const chosenVariables = payload.variables
        if (chosenVariables.some((item) => item.join('.') === changedItem.join('.'))) return
      }

      const newPayload = produce(payload, (draft) => {
        draft.variables = newList
        if (newList.length === 0) draft.output_type = VarType.any
      })
      onChange(newPayload)
    },
    [onChange, payload],
  )

  const filterVar = useCallback(
    (varPayload: Var) => {
      if (payload.output_type === VarType.any) return true
      return varPayload.type === payload.output_type
    },
    [payload.output_type],
  )

  const [isEditGroupName, setIsEditGroupName] = useState(false)
  const groupNameInputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (isEditGroupName) groupNameInputRef.current?.focus()
  }, [isEditGroupName])

  const handleGroupNameChange = useCallback(
    (e: ChangeEvent<any>) => {
      replaceSpaceWithUnderscoreInVarNameInput(e.target)
      const value = e.target.value
      const { isValid, errorKey, errorMessageKey } = checkKeys([value], false)
      if (!isValid) {
        toast.error(
          t(($) => $[`varKeyError.${errorMessageKey}`], { ns: 'appDebug', key: errorKey }),
        )
        return
      }
      onGroupNameChange?.(value)
    },
    [onGroupNameChange, t],
  )

  return (
    <Field
      className="group"
      title={
        groupEnabled ? (
          <div className="flex items-center">
            <div className="flex items-center normal-case!">
              <span aria-hidden className="me-0.5 i-custom-vender-line-files-folder size-3.5" />
              {!isEditGroupName ? (
                readOnly ? (
                  <div className="flex h-6 items-center rounded-lg px-1 system-sm-semibold text-text-secondary">
                    {payload.group_name}
                  </div>
                ) : (
                  <button
                    type="button"
                    className="flex h-6 cursor-text items-center rounded-lg border-0 bg-transparent px-1 system-sm-semibold text-text-secondary hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                    onClick={() => setIsEditGroupName(true)}
                  >
                    {payload.group_name}
                  </button>
                )
              ) : (
                <input
                  ref={groupNameInputRef}
                  type="text"
                  disabled={readOnly}
                  className="h-6 rounded-lg border border-components-input-border-active bg-components-input-bg-normal px-1 text-text-primary focus:outline-hidden"
                  // style={{
                  //   width: `${((payload.group_name?.length || 0) + 1) / 2}em`,
                  // }}
                  size={payload.group_name?.length} // to fit the input width
                  value={payload.group_name}
                  onChange={handleGroupNameChange}
                  onBlur={() => setIsEditGroupName(false)}
                  maxLength={30}
                />
              )}
            </div>
            {canRemove && (
              <button
                type="button"
                aria-label={t(($) => $['operation.delete'], { ns: 'common' })}
                className="ms-0.5 hidden rounded-md p-1 text-text-tertiary group-hover:block hover:bg-state-destructive-hover hover:text-text-destructive focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                onClick={onRemove}
              >
                <RiDeleteBinLine className="size-4" />
              </button>
            )}
          </div>
        ) : (
          t(($) => $[`${i18nPrefix}.title`], { ns: 'workflow' })
        )
      }
      operations={
        <div className="flex h-6 items-center space-x-2">
          {payload.variables.length > 0 && (
            <div className="flex h-4.5 items-center rounded-[5px] border border-divider-deep px-1 system-2xs-medium-uppercase text-text-tertiary">
              {payload.output_type}
            </div>
          )}
          {!readOnly ? (
            <VarReferencePicker
              isAddBtnTrigger
              readonly={false}
              nodeId={nodeId}
              isShowNodeName
              value={[]}
              onChange={handleAddVariable}
              defaultVarKindType={VarKindType.variable}
              filterVar={filterVar}
              availableVars={availableVars}
            />
          ) : undefined}
        </div>
      }
    >
      <VarList
        readonly={readOnly}
        nodeId={nodeId}
        list={payload.variables}
        onChange={handleListChange}
        filterVar={filterVar}
      />
    </Field>
  )
}
export default React.memo(VarGroupItem)
