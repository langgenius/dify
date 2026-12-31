import type { ReasoningConfigValue } from './reasoning-config-form'
import type { CredentialFormSchema } from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { ToolFormSchema } from '@/app/components/tools/utils/to-form-schema'
import type { ValueSelector, Var } from '@/app/components/workflow/types'
import { produce } from 'immer'
import { FormTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { reasoningShowOnConditionMet } from '@/app/components/plugins/plugin-detail-panel/tool-selector/utils/show-on'
import { VarKindType } from '@/app/components/workflow/nodes/_base/types'
import { VarType } from '@/app/components/workflow/types'

export const getVarKindType = (type: string) => {
  if (type === FormTypeEnum.file || type === FormTypeEnum.files) return VarKindType.variable

  const constantInputTypes: FormTypeEnum[] = [
    FormTypeEnum.select,
    FormTypeEnum.checkbox,
    FormTypeEnum.textNumber,
    FormTypeEnum.array,
    FormTypeEnum.object,
    FormTypeEnum.date,
    FormTypeEnum.dateRange,
  ]
  if (constantInputTypes.includes(type as FormTypeEnum)) return VarKindType.constant

  if (type === FormTypeEnum.textInput || type === FormTypeEnum.secretInput) return VarKindType.mixed

  return undefined
}

export const resolveTargetVarType = (type: string) => {
  if (type === FormTypeEnum.textInput || type === FormTypeEnum.secretInput) return VarType.string
  if (type === FormTypeEnum.textNumber) return VarType.number
  if (type === FormTypeEnum.files) return VarType.arrayFile
  if (type === FormTypeEnum.file) return VarType.file
  if (type === FormTypeEnum.checkbox) return VarType.boolean
  if (type === FormTypeEnum.object) return VarType.object
  if (type === FormTypeEnum.array) return VarType.arrayObject

  return VarType.string
}

export const createFilterVar = (type: string) => {
  if (type === FormTypeEnum.textNumber)
    return (varPayload: Var) => varPayload.type === VarType.number

  if (
    type === FormTypeEnum.textInput ||
    type === FormTypeEnum.secretInput ||
    type === FormTypeEnum.date
  )
    return (varPayload: Var) => {
      const textVarTypes: VarType[] = [VarType.string, VarType.number, VarType.secret]
      return textVarTypes.includes(varPayload.type)
    }

  if (type === FormTypeEnum.file || type === FormTypeEnum.files)
    return (varPayload: Var) => {
      const fileVarTypes: VarType[] = [VarType.file, VarType.arrayFile]
      return fileVarTypes.includes(varPayload.type)
    }

  if (type === FormTypeEnum.checkbox)
    return (varPayload: Var) => varPayload.type === VarType.boolean

  if (type === FormTypeEnum.object) return (varPayload: Var) => varPayload.type === VarType.object

  if (type === FormTypeEnum.array)
    return (varPayload: Var) => {
      const arrayVarTypes: VarType[] = [
        VarType.array,
        VarType.arrayString,
        VarType.arrayNumber,
        VarType.arrayObject,
      ]
      return arrayVarTypes.includes(varPayload.type)
    }

  return undefined
}

export const coerceReasoningScalarDefault = (schema: ToolFormSchema): unknown => {
  const raw = schema.default
  const formType = schema.type
  if (
    schema._type === 'boolean' ||
    formType === FormTypeEnum.checkbox ||
    formType === FormTypeEnum.boolean
  ) {
    if (typeof raw === 'string') return raw === 'true' || raw === '1'
    if (typeof raw === 'boolean') return raw
    return false
  }
  if (formType === FormTypeEnum.textNumber) {
    if (typeof raw === 'string' && raw !== '') return Number.parseFloat(raw)
    if (typeof raw === 'number') return raw
    return ''
  }
  return raw ?? null
}

export const resetReasoningConfigEntry = (
  schema: ToolFormSchema,
  previousEntry?: ReasoningConfigValue[string],
): ReasoningConfigValue[string] => {
  const auto = previousEntry?.auto ?? 0
  return {
    auto,
    value:
      auto === 1
        ? null
        : {
            type: getVarKindType(schema.type),
            value: coerceReasoningScalarDefault(schema),
          },
  }
}

export const getVisibleSelectOptions = (
  options: NonNullable<ToolFormSchema['options']>,
  value: ReasoningConfigValue,
  language: string,
) => {
  return options
    .filter((option) => {
      if (option.show_on?.length)
        return option.show_on.every((showOnItem) => reasoningShowOnConditionMet(value, showOnItem))

      return true
    })
    .map((option) => ({
      value: option.value,
      name: option.label[language] || option.label.en_US,
    }))
}

export const updateInputAutoState = (
  value: ReasoningConfigValue,
  variable: string,
  enabled: boolean,
  type: string,
) => {
  return {
    ...value,
    [variable]: {
      value: enabled ? null : { type: getVarKindType(type), value: null },
      auto: enabled ? (1 as const) : (0 as const),
    },
  }
}

export const updateVariableTypeValue = (
  value: ReasoningConfigValue,
  variable: string,
  newType: VarKindType,
  defaultValue: unknown,
) => {
  return produce(value, (draft) => {
    draft[variable]!.value = {
      type: newType,
      value: newType === VarKindType.variable ? '' : defaultValue,
    }
  })
}

export const updateReasoningValue = (
  value: ReasoningConfigValue,
  variable: string,
  type: string,
  newValue: unknown,
) => {
  return produce(value, (draft) => {
    draft[variable]!.value = {
      type: getVarKindType(type),
      value: newValue,
    }
  })
}

export const mergeReasoningValue = (
  value: ReasoningConfigValue,
  variable: string,
  newValue: Record<string, unknown>,
) => {
  return produce(value, (draft) => {
    const currentValue = draft[variable]!.value as Record<string, unknown> | undefined
    draft[variable]!.value = {
      ...currentValue,
      ...newValue,
    }
  })
}

export const updateVariableSelectorValue = (
  value: ReasoningConfigValue,
  variable: string,
  newValue: ValueSelector | string,
) => {
  return produce(value, (draft) => {
    draft[variable]!.value = {
      type: VarKindType.variable,
      value: newValue,
    }
  })
}

export const getFieldFlags = (type: string, varInput?: ReasoningConfigValue[string]['value']) => {
  const isDateRange = type === FormTypeEnum.dateRange
  const isDate = type === FormTypeEnum.date
  const isString = type === FormTypeEnum.textInput || type === FormTypeEnum.secretInput
  const isNumber = type === FormTypeEnum.textNumber
  const isObject = type === FormTypeEnum.object
  const isArray = type === FormTypeEnum.array
  const isFile = type === FormTypeEnum.file || type === FormTypeEnum.files
  const isBoolean = type === FormTypeEnum.checkbox
  const isSelect = type === FormTypeEnum.select
  const isAppSelector = type === FormTypeEnum.appSelector
  const isModelSelector = type === FormTypeEnum.modelSelector
  const isConstant = varInput?.type === VarKindType.constant || !varInput?.type

  return {
    isString,
    isNumber,
    isObject,
    isArray,
    isShowJSONEditor: isObject || isArray,
    isFile,
    isBoolean,
    isSelect,
    isAppSelector,
    isModelSelector,
    isDate,
    isDateRange,
    showTypeSwitch: isNumber || isObject || isArray || isDate,
    isConstant,
    showVariableSelector: isFile || varInput?.type === VarKindType.variable,
  }
}

export const createPickerProps = ({
  type,
  value,
  language,
  schema,
}: {
  type: string
  value: ReasoningConfigValue
  language: string
  schema: ToolFormSchema
}) => {
  return {
    filterVar: createFilterVar(type),
    schema: schema as Partial<CredentialFormSchema>,
    targetVarType: resolveTargetVarType(type),
    selectItems: schema.options ? getVisibleSelectOptions(schema.options, value, language) : [],
  }
}

export const getFieldTitle = (labels: { [key: string]: string }, language: string) => {
  return labels[language] || labels.en_US
}
