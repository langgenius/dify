'use client'
import type { SelectProps } from '@langgenius/dify-ui/select'
import type { ChangeEvent, ComponentProps } from 'react'
import type {
  CredentialFormSchema,
  CredentialFormSchemaNumberInput,
  CredentialFormSchemaSelect,
} from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { Var } from '@/app/components/workflow/types'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { memo, useCallback, useMemo } from 'react'
import { FormTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { useLanguage } from '@/app/components/header/account-setting/model-provider-page/hooks'
import FormInputDynamicTreeSelect from '@/app/components/workflow/nodes/_base/components/form-input-dynamic-tree-select'
import { VarKindType } from '@/app/components/workflow/nodes/_base/types'

type Props = Pick<SelectProps<string>, 'onOpenChange'> & {
  schema: Partial<CredentialFormSchema>
  readonly: boolean
  value: string | string[]
  onChange: (value: string | number | string[], varKindType: VarKindType, varInfo?: Var) => void
  onPanelOpenChange?: ComponentProps<typeof FormInputDynamicTreeSelect>['onPanelOpenChange']
  isLoading?: boolean
}

const DEFAULT_SCHEMA = {} as CredentialFormSchema

const normalizeDynamicTreeConstantValue = (raw: string | string[]): string[] => {
  if (Array.isArray(raw)) return raw.filter((item) => typeof item === 'string')

  if (typeof raw === 'string' && raw) return [raw]

  return []
}

const normalizeTreeMultipleFlag = (schema: Partial<CredentialFormSchema>): boolean => {
  const m = (schema as CredentialFormSchemaSelect & { multiple?: boolean | string | number })
    .multiple
  if (typeof m === 'string') {
    const normalized = m.trim().toLowerCase()
    if (normalized === 'true') return true
    if (normalized === 'false') return false
  }
  return m === true || m === 1
}

const ConstantField = ({
  schema = DEFAULT_SCHEMA,
  readonly,
  value,
  onChange,
  onOpenChange,
  onPanelOpenChange,
  isLoading,
}: Props) => {
  const language = useLanguage()
  const placeholder = (schema as CredentialFormSchemaSelect).placeholder
  const selectOptions = useMemo(() => {
    if (schema.type !== FormTypeEnum.select && schema.type !== FormTypeEnum.dynamicSelect) return []

    return (schema as CredentialFormSchemaSelect).options.map((option) => ({
      value: String(option.value),
      name: option.label[language] || option.label.en_US,
    }))
  }, [language, schema])
  const selectedOption = useMemo(() => {
    return selectOptions.find((option) => option.value === String(value)) ?? null
  }, [selectOptions, value])
  const handleStaticChange = useCallback(
    (e: ChangeEvent<HTMLInputElement>) => {
      const value = e.target.value === '' ? '' : Number.parseFloat(e.target.value)
      onChange(value, VarKindType.constant)
    },
    [onChange],
  )
  const handleSelectChange = useCallback(
    (value: string | number) => {
      value = value === null ? '' : value
      onChange(value, VarKindType.constant)
    },
    [onChange],
  )

  const treeMultiple = normalizeTreeMultipleFlag(schema)

  return (
    <>
      {(schema.type === FormTypeEnum.select || schema.type === FormTypeEnum.dynamicSelect) && (
        <Select
          value={selectedOption?.value ?? null}
          disabled={readonly || isLoading}
          onValueChange={(nextValue) => nextValue && handleSelectChange(nextValue)}
          onOpenChange={onOpenChange}
        >
          <SelectTrigger
            aria-label={selectedOption?.name ?? placeholder?.[language] ?? placeholder?.en_US}
            disabled={readonly || isLoading}
          >
            <SelectValue>
              {selectedOption?.name ?? placeholder?.[language] ?? placeholder?.en_US ?? ''}
            </SelectValue>
            <SelectIcon />
          </SelectTrigger>
          <SelectContent>
            {selectOptions.map((option) => (
              <SelectItem key={option.value} value={option.value}>
                <SelectItemText>{option.name}</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
      {schema.type === FormTypeEnum.dynamicTreeSelect && (
        <FormInputDynamicTreeSelect
          disabled={readonly}
          isLoading={isLoading}
          multiple={treeMultiple}
          value={normalizeDynamicTreeConstantValue(value)}
          options={(schema as CredentialFormSchemaSelect).options}
          onChange={(vals) => {
            if (treeMultiple) onChange(vals, VarKindType.constant)
            else onChange(vals[0] ?? '', VarKindType.constant)
          }}
          onPanelOpenChange={onPanelOpenChange}
          placeholder={placeholder?.[language] || placeholder?.en_US}
          language={language}
        />
      )}
      {schema.type === FormTypeEnum.textNumber && (
        <input
          type="number"
          className="h-8 w-full overflow-hidden rounded-lg bg-workflow-block-parma-bg p-2 text-[13px] leading-8 font-normal text-text-secondary placeholder:text-components-input-text-placeholder focus:outline-hidden"
          value={typeof value === 'string' || typeof value === 'number' ? String(value) : ''}
          onChange={handleStaticChange}
          readOnly={readonly}
          placeholder={placeholder?.[language] || placeholder?.en_US}
          min={(schema as CredentialFormSchemaNumberInput).min}
          max={(schema as CredentialFormSchemaNumberInput).max}
        />
      )}
    </>
  )
}
export default memo(ConstantField)
