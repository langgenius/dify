'use client'

import type { ResourceVarInputs } from '../types'
import type {
  CredentialFormSchema,
  FormOption,
  TypeWithI18N,
} from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { ValueSelector, Var } from '@/app/components/workflow/types'
import { FormTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { toolSettingShowOnConditionMet } from '@/app/components/plugins/plugin-detail-panel/tool-selector/utils/show-on'
import { VarType } from '@/app/components/workflow/types'
import { VarKindType } from '../types'

export type FormInputSchema = Omit<CredentialFormSchema, 'default'> &
  Partial<{
    default: unknown
    min: number
    max: number
    _type: FormTypeEnum
    multiple: boolean | string | number
    options: FormOption[]
    placeholder: TypeWithI18N
    scope: string
  }>

type FormInputValue = ResourceVarInputs[string] | undefined

type ShowOnCondition = {
  variable: string
  value: string
}

type OptionLabel = string | Record<string, string>

type SelectableOption = {
  children?: SelectableOption[]
  icon?: string
  label: OptionLabel
  show_on?: ShowOnCondition[]
  value: string
}

export type SelectItem = {
  icon?: string
  name: string
  value: string
}

/** Serialized sibling parameter values for plugin dynamic-options API (`parameter_values` query). */
export function serializeResourceVarInputsForDynamicOptions(
  inputs: ResourceVarInputs,
): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const [key, entry] of Object.entries(inputs)) {
    if (!entry) continue
    if (entry.type === VarKindType.constant) out[key] = entry.value
    else out[key] = { kind: entry.type, value: entry.value }
  }
  return out
}

type FormInputState = {
  defaultValue: unknown
  isAppSelector: boolean
  isArray: boolean
  isBoolean: boolean
  isCheckbox: boolean
  isConstant: boolean
  isDate: boolean
  isDateRange: boolean
  isDynamicSelect: boolean
  isDynamicTreeSelect: boolean
  isFile: boolean
  isFiles: boolean
  isModelSelector: boolean
  isMultipleSelect: boolean
  isNumber: boolean
  isObject: boolean
  isSelect: boolean
  isShowJSONEditor: boolean
  isString: boolean
  options: FormOption[]
  placeholder?: TypeWithI18N
  scope?: string
  showVariableSelector: boolean
  showTypeSwitch: boolean
  variable: string
}

const optionMatchesValue = (values: ResourceVarInputs, showOnItem: ShowOnCondition) =>
  toolSettingShowOnConditionMet(values, showOnItem)

const getOptionLabel = (option: SelectableOption, language: string) => {
  if (typeof option.label === 'string') return option.label

  return option.label[language] || option.label.en_US || option.value
}

const normalizeMultipleFlag = (multiple: FormInputSchema['multiple']) => {
  if (typeof multiple === 'string') {
    const normalized = multiple.trim().toLowerCase()
    if (normalized === 'true') return true
    if (normalized === 'false') return false
  }

  return multiple === true || multiple === 1
}

export const getFormInputState = (
  schema: FormInputSchema,
  varInput: FormInputValue,
): FormInputState => {
  const {
    default: defaultValue,
    multiple = false,
    options = [],
    placeholder,
    scope,
    type,
    variable,
    _type,
  } = schema

  const isDateRange = type === FormTypeEnum.dateRange
  const isDate = type === FormTypeEnum.date
  const isString = type === FormTypeEnum.textInput || type === FormTypeEnum.secretInput
  const isNumber = type === FormTypeEnum.textNumber
  const isObject = type === FormTypeEnum.object
  const isArray = type === FormTypeEnum.array
  const isShowJSONEditor = isObject || isArray
  const isFile = type === FormTypeEnum.file || type === FormTypeEnum.files
  const isFiles = type === FormTypeEnum.files
  const isBoolean = _type === FormTypeEnum.boolean
  const isCheckbox = _type === FormTypeEnum.checkbox
  const isSelect = type === FormTypeEnum.select
  const isDynamicSelect = type === FormTypeEnum.dynamicSelect
  const isDynamicTreeSelect = type === FormTypeEnum.dynamicTreeSelect
  const isAppSelector = type === FormTypeEnum.appSelector
  const isModelSelector = type === FormTypeEnum.modelSelector
  const showTypeSwitch = isNumber || isBoolean || isObject || isArray || isSelect || isDate
  const isConstant = varInput?.type === VarKindType.constant || !varInput?.type
  const showVariableSelector = isFile || varInput?.type === VarKindType.variable
  const isMultipleSelect =
    normalizeMultipleFlag(multiple) && (isSelect || isDynamicSelect || isDynamicTreeSelect)

  return {
    defaultValue,
    isAppSelector,
    isArray,
    isBoolean,
    isCheckbox,
    isConstant,
    isDate,
    isDateRange,
    isDynamicSelect,
    isDynamicTreeSelect,
    isFile,
    isFiles,
    isModelSelector,
    isMultipleSelect,
    isNumber,
    isObject,
    isSelect,
    isShowJSONEditor,
    isString,
    options,
    placeholder,
    scope,
    showTypeSwitch,
    showVariableSelector,
    variable,
  }
}

export const getTargetVarType = (state: FormInputState) => {
  if (state.isString) return VarType.string
  if (state.isNumber) return VarType.number
  if (state.isFile) return state.isFiles ? VarType.arrayFile : VarType.file
  if (state.isSelect && state.isMultipleSelect) return VarType.arrayString
  if (state.isSelect) return VarType.string
  if (state.isBoolean) return VarType.boolean
  if (state.isObject) return VarType.object
  if (state.isArray) return VarType.arrayObject
  return VarType.string
}

export const getFilterVar = (state: FormInputState) => {
  if (state.isNumber) return (varPayload: Var) => varPayload.type === VarType.number
  if (state.isSelect && state.isMultipleSelect)
    return (varPayload: Var) => {
      const stringArrayVariableTypes: readonly VarType[] = [VarType.array, VarType.arrayString]
      return stringArrayVariableTypes.includes(varPayload.type)
    }
  if (state.isString || state.isDate)
    return (varPayload: Var) => {
      const textVariableTypes: readonly VarType[] = [VarType.string, VarType.number, VarType.secret]
      return textVariableTypes.includes(varPayload.type)
    }
  if (state.isFile)
    return (varPayload: Var) => {
      const fileVariableTypes: readonly VarType[] = [VarType.file, VarType.arrayFile]
      return fileVariableTypes.includes(varPayload.type)
    }
  if (state.isBoolean) return (varPayload: Var) => varPayload.type === VarType.boolean
  if (state.isObject) return (varPayload: Var) => varPayload.type === VarType.object
  if (state.isArray)
    return (varPayload: Var) => {
      const arrayVariableTypes: readonly VarType[] = [
        VarType.array,
        VarType.arrayString,
        VarType.arrayNumber,
        VarType.arrayObject,
      ]
      return arrayVariableTypes.includes(varPayload.type)
    }
  return undefined
}

export const getVarKindType = (state: FormInputState) => {
  if (state.isFile) return VarKindType.variable
  if (
    state.isSelect ||
    state.isDynamicSelect ||
    state.isDynamicTreeSelect ||
    state.isBoolean ||
    state.isNumber ||
    state.isArray ||
    state.isObject ||
    state.isDate ||
    state.isDateRange
  )
    return VarKindType.constant
  if (state.isString) return VarKindType.mixed
  return undefined
}

export const filterVisibleOptions = (options: SelectableOption[], values: ResourceVarInputs) =>
  options.filter((option) => {
    if (option.show_on?.length)
      return option.show_on.every((showOnItem) => optionMatchesValue(values, showOnItem))
    return true
  })

export const mapSelectItems = (options: SelectableOption[], language: string): SelectItem[] =>
  options.map((option) => ({
    icon: option.icon,
    name: getOptionLabel(option, language),
    value: option.value,
  }))

export const getSelectedLabels = (
  selectedValues: string[] | undefined,
  options: SelectableOption[],
  language: string,
) => {
  if (!selectedValues?.length) return ''

  const selectedOptions = options.filter((option) => selectedValues.includes(option.value))
  if (selectedOptions.length <= 2) {
    return selectedOptions.map((option) => getOptionLabel(option, language)).join(', ')
  }

  return `${selectedOptions.length} selected`
}

export const getCheckboxListOptions = (options: SelectableOption[], language: string) =>
  options.map((option) => ({
    label: getOptionLabel(option, language),
    value: option.value,
  }))

export const getCheckboxListValue = (
  currentValue: unknown,
  defaultValue: unknown,
  availableOptions: SelectableOption[],
) => {
  let current: string[] = []

  if (Array.isArray(currentValue)) current = currentValue
  else if (typeof currentValue === 'string') current = [currentValue]
  else if (Array.isArray(defaultValue)) current = defaultValue

  const allowedValues = new Set(availableOptions.map((option) => option.value))
  return current.filter((item) => allowedValues.has(item))
}

export const normalizeVariableSelectorValue = (value: ValueSelector | string) => value || ''
