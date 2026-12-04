'use client'
import type { FC } from 'react'
import type { OutputVar } from '../../../code/types'
import { Input } from '@langgenius/dify-ui/input'
import { useDebounceFn } from 'ahooks'
import { produce } from 'immer'
import * as React from 'react'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { VarType } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { checkKeys, replaceSpaceWithUnderscoreInVarNameInput } from '@/utils/var'
import RemoveButton from '../remove-button'
import VarTypePicker from './var-type-picker'

type Props = Readonly<{
  readonly: boolean
  outputs: OutputVar
  outputKeyOrders: string[]
  onChange: (payload: OutputVar, changedIndex?: number, newKey?: string) => void
  onRemove: (index: number) => void
}>

const OutputVarList: FC<Props> = ({ readonly, outputs, outputKeyOrders, onChange, onRemove }) => {
  const { t } = useTranslation(['appDebug', 'workflow'])
  // A name being typed that another row already holds. `outputs` is keyed by name, so it
  // stays here instead of being committed over the other row's entry.
  const [pendingName, setPendingName] = useState<{ index: number; name: string } | null>(null)

  const list = outputKeyOrders.map((key) => {
    return {
      variable: key,
      variable_type: outputs[key]?.type ?? VarType.string,
    }
  })

  const { run: validateVarInput } = useDebounceFn(
    (existingVariables: typeof list, newKey: string) => {
      const result = checkKeys([newKey], true)
      if (!result.isValid) {
        toast.error(
          t(($) => $[`varKeyError.${result.errorMessageKey}`], {
            ns: 'appDebug',
            key: result.errorKey,
          }),
        )
        return
      }
      if (existingVariables.some((key) => key.variable?.trim() === newKey.trim())) {
        toast.error(t(($) => $['varKeyError.keyAlreadyExists'], { ns: 'appDebug', key: newKey }))
      }
    },
    { wait: 500 },
  )

  const handleVarNameChange = useCallback(
    (index: number) => {
      return (e: React.ChangeEvent<HTMLInputElement>) => {
        const oldKey = list[index]!.variable

        replaceSpaceWithUnderscoreInVarNameInput(e.target)
        const newKey = e.target.value

        const otherVariables = list.filter((_, itemIndex) => itemIndex !== index)
        validateVarInput(otherVariables, newKey)

        if (otherVariables.some((item) => item.variable === newKey)) {
          setPendingName({ index, name: newKey })
          return
        }
        setPendingName(null)

        const newOutputs = produce(outputs, (draft) => {
          draft[newKey] = draft[oldKey]!
          // Only delete old key if no other entry shares this name
          if (!list.some((item, i) => i !== index && item.variable === oldKey)) delete draft[oldKey]
        })
        onChange(newOutputs, index, newKey)
      }
    },
    [list, onChange, outputs, validateVarInput],
  )

  const handleVarNameBlur = useCallback(() => {
    setPendingName(null)
  }, [])

  const handleVarTypeChange = useCallback(
    (index: number) => {
      return (value: VarType) => {
        const key = list[index]!.variable
        const newOutputs = produce(outputs, (draft) => {
          draft[key]!.type = value
        })
        onChange(newOutputs)
      }
    },
    [list, onChange, outputs],
  )

  const handleVarRemove = useCallback(
    (index: number) => {
      return () => {
        onRemove(index)
      }
    },
    [onRemove],
  )

  return (
    <div className="space-y-2">
      {list.map((item, index) => (
        <div className="flex items-center space-x-1" key={index}>
          <Input
            readOnly={readonly}
            value={pendingName?.index === index ? pendingName.name : item.variable}
            onChange={handleVarNameChange(index)}
            onBlur={handleVarNameBlur}
            aria-label={t(($) => $['common.variableNamePlaceholder'], { ns: 'workflow' })}
            placeholder={t(($) => $['common.variableNamePlaceholder'], { ns: 'workflow' })}
            className="grow"
          />
          <VarTypePicker
            readonly={readonly}
            value={item.variable_type}
            onChange={handleVarTypeChange(index)}
          />
          {!readonly && <RemoveButton onClick={handleVarRemove(index)} />}
        </div>
      ))}
    </div>
  )
}
export default React.memo(OutputVarList)
