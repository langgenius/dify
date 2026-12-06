'use client'
import type { FC } from 'react'
import type { OutputVar } from '../../../code/types'
import { Field, FieldError } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'
import { produce } from 'immer'
import * as React from 'react'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { VarType } from '@/app/components/workflow/types'
import { checkKey, replaceSpaceWithUnderscoreInVarNameInput } from '@/utils/var'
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

  const list = outputKeyOrders.map((key) => {
    return {
      variable: key,
      variable_type: outputs[key]?.type ?? VarType.string,
    }
  })

  const [invalidName, setInvalidName] = useState<{
    index: number
    originalKey: string
    value: string
    errorKey: Exclude<ReturnType<typeof checkKey>, true>
  } | null>(null)

  const handleVarNameChange = useCallback(
    (index: number) => {
      return (e: React.ChangeEvent<HTMLInputElement>) => {
        const oldKey = list[index]!.variable

        replaceSpaceWithUnderscoreInVarNameInput(e.target)
        const newKey = e.target.value

        if (newKey === oldKey) {
          setInvalidName(null)
          return
        }

        const validation = checkKey(newKey)
        const isDuplicate =
          Object.hasOwn(outputs, newKey) ||
          list.some((item, i) => i !== index && item.variable.trim() === newKey.trim())
        if (validation !== true || isDuplicate) {
          setInvalidName({
            index,
            originalKey: oldKey,
            value: newKey,
            errorKey: validation === true ? 'keyAlreadyExists' : validation,
          })
          return
        }

        setInvalidName(null)
        const newOutputs = produce(outputs, (draft) => {
          draft[newKey] = draft[oldKey]!
          // Only delete old key if no other entry shares this name
          if (!list.some((item, i) => i !== index && item.variable === oldKey)) delete draft[oldKey]
        })
        onChange(newOutputs, index, newKey)
      }
    },
    [list, onChange, outputs],
  )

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
      {list.map((item, index) => {
        const draft =
          !readonly && invalidName?.index === index && invalidName.originalKey === item.variable
            ? invalidName
            : null

        return (
          <div className="flex items-start gap-1" key={index}>
            <Field invalid={!!draft} className="min-w-0 grow">
              <Input
                readOnly={readonly}
                value={draft?.value ?? item.variable}
                onChange={handleVarNameChange(index)}
                onBlur={() => setInvalidName(null)}
                aria-label={t(($) => $['common.variableNamePlaceholder'], { ns: 'workflow' })}
                placeholder={t(($) => $['common.variableNamePlaceholder'], { ns: 'workflow' })}
              />
              {draft && (
                <FieldError match>
                  {t(($) => $[`varKeyError.${draft.errorKey}`], {
                    ns: 'appDebug',
                    key: draft.value,
                  })}
                </FieldError>
              )}
            </Field>
            <VarTypePicker
              readonly={readonly}
              value={item.variable_type}
              onChange={handleVarTypeChange(index)}
            />
            {!readonly && <RemoveButton onClick={handleVarRemove(index)} />}
          </div>
        )
      })}
    </div>
  )
}
export default React.memo(OutputVarList)
