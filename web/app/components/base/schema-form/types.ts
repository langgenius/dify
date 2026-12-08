import type { ReactNode } from 'react'
import type { Locale } from '@/i18n/locale'

export type TypeWithI18N<T = string> = {
  en_US: T
  zh_Hans: T
  [key: string]: T
}

export type FormShowOnObject = {
  variable: string
  value: string
}

export const FormTypeEnum = {
  textInput: 'text-input',
  textNumber: 'number-input',
  secretInput: 'secret-input',
  select: 'select',
  radio: 'radio',
  checkbox: 'checkbox',
  files: 'files',
  file: 'file',
  modelSelector: 'model-selector',
  toolSelector: 'tool-selector',
  multiToolSelector: 'array[tools]',
  appSelector: 'app-selector',
  dynamicSelect: 'dynamic-select',
  boolean: 'boolean',
} as const

export type FormTypeEnum = (typeof FormTypeEnum)[keyof typeof FormTypeEnum]

export type FormOption = {
  label: string | TypeWithI18N | Record<Locale, string>
  value: string
  show_on?: FormShowOnObject[]
  icon?: string
}

export type DynamicSelectParams = {
  plugin_id: string
  provider: string
  action: string
  parameter: string
  credential_id: string
  credentials?: Record<string, unknown>
}

export type FormSchema = {
  type: FormTypeEnum
  name: string
  label: string | ReactNode | TypeWithI18N | Record<Locale, string>
  required: boolean
  multiple?: boolean
  default?: unknown
  description?: string | TypeWithI18N | Record<Locale, string>
  tooltip?: string | TypeWithI18N | Record<Locale, string>
  show_on?: FormShowOnObject[]
  url?: string
  scope?: string
  help?: string | TypeWithI18N | Record<Locale, string>
  placeholder?: string | TypeWithI18N | Record<Locale, string>
  options?: FormOption[]
  labelClassName?: string
  fieldClassName?: string
  showRadioUI?: boolean
  disabled?: boolean
  showCopy?: boolean
  dynamicSelectParams?: DynamicSelectParams
}

export type SchemaFormValues = Record<string, unknown>

export type SchemaFieldValidate = (
  schema: FormSchema,
  value: unknown,
  values: SchemaFormValues,
) => string | string[] | null | undefined
