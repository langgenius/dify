import type {
  ParametersSchema,
  PluginDeclaration,
  TriggerEvent,
  TriggerEventParameter,
} from '@/app/components/plugins/types'
import type { Locale } from '@/i18n/locale'
import type { PluginLanguage } from '@/i18n/metadata'
import { FormTypeEnum } from '@/app/components/base/form/types'

type LocalizedText = Record<Locale | PluginLanguage, string>
type TriggerCredentialSchema =
  PluginDeclaration['trigger']['subscription_constructor']['credentials_schema'][number]
type NormalizeParameterOptionsConfig = {
  fallbackLabelToValue?: boolean
  includeIcon?: boolean
}

export const isRecord = (value: unknown): value is Record<string, unknown> => {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

export const getString = (value: unknown): string => {
  return typeof value === 'string' ? value : ''
}

export const getBoolean = (value: unknown): boolean => {
  return value === true
}

export const getNumber = (value: unknown): number | undefined => {
  return typeof value === 'number' ? value : undefined
}

export const getObjectString = (value: unknown, key: string): string => {
  if (!isRecord(value)) return ''

  return Object.hasOwn(value, key) ? getString(value[key]) : ''
}

export const getRecord = (value: unknown, key: string): Record<string, unknown> | undefined => {
  if (!isRecord(value)) return undefined

  const child = Object.hasOwn(value, key) ? value[key] : undefined
  return isRecord(child) ? child : undefined
}

export const getRecordArray = (value: unknown, key: string): Record<string, unknown>[] => {
  if (!isRecord(value)) return []

  const child = Object.hasOwn(value, key) ? value[key] : undefined
  return Array.isArray(child) ? child.filter(isRecord) : []
}

export const getStringArray = (value: unknown): string[] => {
  return Array.isArray(value) ? value.filter((item) => typeof item === 'string') : []
}

/**
 * Normalizes backend i18n objects (which may use snake_case or BCP-47 keys) into the full
 * UI locale + plugin language map with `en_US` / `fallback` defaults.
 */
export const normalizeI18nObject = (value: unknown, fallback = ''): LocalizedText => {
  const en = getObjectString(value, 'en_US') || getObjectString(value, 'en-US') || fallback
  const zhHans = getObjectString(value, 'zh_Hans') || getObjectString(value, 'zh-Hans') || en
  const ja = getObjectString(value, 'ja_JP') || getObjectString(value, 'ja-JP') || en
  const ptBr = getObjectString(value, 'pt_BR') || getObjectString(value, 'pt-BR') || en
  const frFr = getObjectString(value, 'fr_FR') || getObjectString(value, 'fr-FR') || en

  return {
    'en-US': en,
    'zh-Hans': zhHans,
    'zh-Hant': en,
    'pt-BR': ptBr,
    'es-ES': en,
    'fr-FR': frFr,
    'de-DE': en,
    'ja-JP': ja,
    'ko-KR': en,
    'lo-LA': en,
    'ru-RU': en,
    'it-IT': en,
    'th-TH': en,
    'uk-UA': en,
    'vi-VN': en,
    'ro-RO': en,
    'pl-PL': en,
    'hi-IN': en,
    'tr-TR': en,
    'fa-IR': en,
    'sl-SI': en,
    'id-ID': en,
    'nl-NL': en,
    'ar-TN': en,
    'az-AZ': en,
    en_US: en,
    zh_Hans: zhHans,
    ja_JP: ja,
    pt_BR: ptBr,
    fr_FR: frFr,
  }
}

const normalizeParameterDefault = (value: unknown) => {
  if (Array.isArray(value)) return value.filter((item) => typeof item === 'string')
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  if (value === undefined || value === null) return undefined
  return typeof value === 'object' ? JSON.stringify(value) : undefined
}

const normalizeFormType = (type: unknown): FormTypeEnum => {
  switch (type) {
    case FormTypeEnum.appSelector:
    case FormTypeEnum.boolean:
    case FormTypeEnum.checkbox:
    case FormTypeEnum.dynamicSelect:
    case FormTypeEnum.file:
    case FormTypeEnum.files:
    case FormTypeEnum.modelSelector:
    case FormTypeEnum.multiToolSelector:
    case FormTypeEnum.radio:
    case FormTypeEnum.secretInput:
    case FormTypeEnum.select:
    case FormTypeEnum.textNumber:
    case FormTypeEnum.textInput:
      return type
    case 'number':
      return FormTypeEnum.textNumber
    case 'string':
    case 'array':
    case 'object':
    default:
      return FormTypeEnum.textInput
  }
}

export const normalizeParameterOptions = (
  options: unknown,
  { fallbackLabelToValue = false, includeIcon = true }: NormalizeParameterOptionsConfig = {},
): NonNullable<ParametersSchema['options']> => {
  if (!Array.isArray(options)) return []

  return options.filter(isRecord).map((option) => {
    const value = getString(option.value)
    const label = normalizeI18nObject(option.label, fallbackLabelToValue ? value : '')
    if (!includeIcon) return { value, label }

    return {
      value,
      label,
      icon: getString(option.icon) || undefined,
    }
  })
}

export const normalizeTriggerCredentialSchema = (
  schema: Record<string, unknown>,
  optionsConfig?: NormalizeParameterOptionsConfig,
): TriggerCredentialSchema => {
  const name = getString(schema.name)

  return {
    name,
    label: normalizeI18nObject(schema.label, name),
    description: normalizeI18nObject(schema.description),
    type: normalizeFormType(schema.type),
    scope: schema.scope ?? undefined,
    required: getBoolean(schema.required),
    default: schema.default ?? undefined,
    options: normalizeParameterOptions(schema.options, optionsConfig),
    help: normalizeI18nObject(schema.help),
    url: getString(schema.url),
    placeholder: normalizeI18nObject(schema.placeholder),
  }
}

export const normalizeTriggerParameterSchema = (
  parameter: Record<string, unknown>,
  optionsConfig?: NormalizeParameterOptionsConfig,
): ParametersSchema => {
  const name = getString(parameter.name)

  return {
    name,
    label: normalizeI18nObject(parameter.label, name),
    type: normalizeFormType(parameter.type),
    auto_generate: parameter.auto_generate ?? undefined,
    template: parameter.template ?? undefined,
    scope: parameter.scope ?? undefined,
    required: getBoolean(parameter.required),
    multiple: getBoolean(parameter.multiple),
    default: normalizeParameterDefault(parameter.default),
    min: parameter.min ?? undefined,
    max: parameter.max ?? undefined,
    precision: parameter.precision ?? undefined,
    options: normalizeParameterOptions(parameter.options, optionsConfig),
    description: normalizeI18nObject(parameter.description),
  }
}

const normalizeTriggerEventParameter = (
  parameter: Record<string, unknown>,
  optionsConfig?: NormalizeParameterOptionsConfig,
): TriggerEventParameter => {
  const name = getString(parameter.name)

  return {
    name,
    label: normalizeI18nObject(parameter.label, name),
    type: getString(parameter.type),
    auto_generate: parameter.auto_generate ?? undefined,
    template: parameter.template ?? undefined,
    scope: parameter.scope ?? undefined,
    required: getBoolean(parameter.required),
    multiple: getBoolean(parameter.multiple),
    default: parameter.default ?? '',
    min: getNumber(parameter.min),
    max: getNumber(parameter.max),
    precision: getNumber(parameter.precision),
    options: normalizeParameterOptions(parameter.options, optionsConfig),
    description: normalizeI18nObject(parameter.description),
  }
}

export const normalizeTriggerEvent = (
  event: Record<string, unknown>,
  optionsConfig?: NormalizeParameterOptionsConfig,
): TriggerEvent => {
  const identity = getRecord(event, 'identity')
  const name = getString(event.name)

  return {
    name,
    identity: {
      author: getString(identity?.author),
      name: getString(identity?.name) || name,
      label: normalizeI18nObject(identity?.label, name),
      provider: getString(identity?.provider) || undefined,
    },
    description: normalizeI18nObject(event.description, name),
    parameters: getRecordArray(event, 'parameters').map((parameter) =>
      normalizeTriggerEventParameter(parameter, optionsConfig),
    ),
    output_schema: getRecord(event, 'output_schema') ?? {},
  }
}
