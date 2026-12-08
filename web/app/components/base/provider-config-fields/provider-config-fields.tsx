'use client'

import type { SecretState } from '@dify/contracts/api/console/workspaces/types.gen'
import type { FieldProps } from '@langgenius/dify-ui/field'
import type { ReactNode } from 'react'
import type {
  ProviderConfigValue,
  ProviderSecretStates,
  RenderableProviderConfig,
  SelectProviderConfig,
} from './types'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Field,
  FieldDescription,
  FieldError,
  FieldItem,
  FieldLabel,
} from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Input } from '@langgenius/dify-ui/input'
import { Radio, RadioGroup } from '@langgenius/dify-ui/radio-group'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useTranslation } from 'react-i18next'
import { SecretInput } from '@/app/components/base/secret-input'
import { TextLink } from '@/app/components/base/text-link'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import {
  coerceProviderConfigValue,
  getInitialProviderConfigValues,
  hasProviderConfigValue,
  isSafeHelpUrl,
} from './utils'

const EMPTY_SELECT_VALUES: readonly string[] = []

function assertExhaustiveRenderable(_value: never): null {
  return null
}

/**
 * Uncontrolled-first renderer for `@dify/contracts` `ProviderConfigResponse` fields inside a Dify
 * UI `<Form>`. Collect submitted values in `<Form onFormSubmit>` with
 * `buildCredentialSecretPayload` (Console write-only secret protocol) or
 * `extractProviderConfigValues` (create-only flat payload).
 */
export type ProviderConfigFieldsProps = {
  configs: readonly RenderableProviderConfig[]
  /**
   * Initial values for non-secret fields applied on mount (uncontrolled).
   * `secret-input` fields are write-only and never read from `defaultValues` (preventing legacy
   * masked values from being prefilled). Callers loading async edit data should mount
   * `ProviderConfigFields` after the data is ready (keeping data hooks inside the overlay body) or
   * key the form when switching records; subsequent changes to `defaultValues` do not reset
   * mounted controls.
   */
  defaultValues?: Readonly<Record<string, unknown>>
  /**
   * Write-only secret state per `secret-input` field name from the Console contract.
   * Configured secrets render an empty input with a localized placeholder indicating that leaving
   * the field blank keeps the saved value (including the trailing hint when provided) and satisfy
   * required validation when left blank.
   */
  secrets?: ProviderSecretStates
  /**
   * Optional change notification across all controls (including `Select`, which does not dispatch
   * native DOM `change` events to a parent `<Form>`). Controls remain uncontrolled via
   * `defaultValues`.
   */
  onFieldChange?: (name: string, value: ProviderConfigValue | undefined) => void
  disabled?: boolean
  className?: string
}

function RequiredMark() {
  return (
    <span aria-hidden="true" className="text-text-destructive-secondary">
      *
    </span>
  )
}

function ProviderConfigHelp({ help, url }: { help?: string; url?: string }) {
  // Keep interactive links outside `FieldDescription` so `aria-describedby` does not flatten the
  // link text and "opens in a new tab" announcement into the control's accessible description.
  if (url) {
    return (
      <p className="py-0.5 body-xs-regular text-text-tertiary">
        <TextLink href={url} target="_blank" className={help ? 'wrap-break-word' : 'break-all'}>
          {help || url}
        </TextLink>
      </p>
    )
  }

  if (help) return <FieldDescription>{help}</FieldDescription>
  return null
}

type SelectOptionItem = {
  value: string
  label: string
}

function buildSelectItems(
  options: SelectProviderConfig['options'],
  storedValues: readonly string[],
  renderI18nObject: ReturnType<typeof useRenderI18nObject>,
): SelectOptionItem[] {
  const items: SelectOptionItem[] = []
  const knownValues = new Set<string>()

  for (const option of options) {
    if (!option.value || knownValues.has(option.value)) continue
    knownValues.add(option.value)
    items.push({
      value: option.value,
      label: renderI18nObject(option.label).trim() || option.value,
    })
  }

  for (const storedValue of storedValues) {
    if (!storedValue || knownValues.has(storedValue)) continue
    knownValues.add(storedValue)
    items.push({ value: storedValue, label: storedValue })
  }

  return items
}

type ProviderConfigFieldRowProps = {
  config: RenderableProviderConfig
  defaultValue: ProviderConfigValue | undefined
  secretState?: SecretState
  onFieldChange?: (name: string, value: ProviderConfigValue | undefined) => void
  disabled: boolean
}

function ProviderConfigFieldRow({
  config,
  defaultValue,
  secretState,
  onFieldChange,
  disabled,
}: ProviderConfigFieldRowProps): ReactNode {
  const { t } = useTranslation(['common'])
  const renderI18nObject = useRenderI18nObject()

  const label = (config.label ? renderI18nObject(config.label).trim() : '') || config.name
  const placeholder =
    (config.placeholder ? renderI18nObject(config.placeholder).trim() : '') || undefined
  const help = (config.help ? renderI18nObject(config.help).trim() : '') || undefined
  const safeUrl = isSafeHelpUrl(config.url) ? config.url : undefined
  const isConfiguredSecret = config.type === 'secret-input' && secretState?.configured === true

  const validate: FieldProps['validate'] = config.required
    ? (controlValue) => {
        const normalized = coerceProviderConfigValue(config, controlValue)
        if (isConfiguredSecret && normalized === '') return null
        if (!hasProviderConfigValue(config, normalized)) {
          return t(($) => $['errorMsg.fieldRequired'], { ns: 'common', field: label })
        }
        return null
      }
    : undefined

  switch (config.type) {
    case 'text-input':
      return (
        <Field name={config.name} disabled={disabled} validate={validate}>
          <div className="flex items-center gap-1">
            <FieldLabel>{label}</FieldLabel>
            {config.required && <RequiredMark />}
          </div>
          <Input
            defaultValue={typeof defaultValue === 'string' ? defaultValue : ''}
            onValueChange={(nextValue) => onFieldChange?.(config.name, nextValue)}
            placeholder={placeholder}
            autoComplete="off"
            aria-required={config.required || undefined}
          />
          <ProviderConfigHelp help={help} url={safeUrl} />
          <FieldError />
        </Field>
      )

    case 'secret-input': {
      const secretHint = secretState?.hint?.trim()
      const secretPlaceholder = isConfiguredSecret
        ? secretHint
          ? t(($) => $['secretInput.configuredWithHintPlaceholder'], {
              ns: 'common',
              hint: secretHint,
            })
          : t(($) => $['secretInput.configuredPlaceholder'], { ns: 'common' })
        : placeholder

      return (
        <Field name={config.name} disabled={disabled} validate={validate}>
          <div className="flex items-center gap-1">
            <FieldLabel>{label}</FieldLabel>
            {config.required && <RequiredMark />}
          </div>
          <SecretInput
            defaultValue=""
            onValueChange={(nextValue) => onFieldChange?.(config.name, nextValue)}
            placeholder={secretPlaceholder}
            aria-required={config.required && !isConfiguredSecret ? true : undefined}
          />
          <ProviderConfigHelp help={help} url={safeUrl} />
          <FieldError />
        </Field>
      )
    }

    case 'boolean':
      return (
        <Field name={config.name} disabled={disabled} validate={validate}>
          <Fieldset
            render={
              <RadioGroup<boolean | null>
                defaultValue={typeof defaultValue === 'boolean' ? defaultValue : null}
                onValueChange={(nextValue) => {
                  if (typeof nextValue === 'boolean') onFieldChange?.(config.name, nextValue)
                }}
                disabled={disabled}
                aria-required={config.required || undefined}
                className="flex flex-col items-stretch gap-1.5"
              />
            }
          >
            <div className="flex items-center gap-1">
              <FieldsetLegend>{label}</FieldsetLegend>
              {config.required && <RequiredMark />}
            </div>
            <div className="flex flex-wrap items-center gap-4">
              <FieldItem>
                <FieldLabel className="flex items-center gap-1.5 system-sm-regular text-text-secondary data-disabled:text-text-disabled">
                  <Radio<boolean | null> value={true} />
                  {t(($) => $['boolean.true'], { ns: 'common' })}
                </FieldLabel>
              </FieldItem>
              <FieldItem>
                <FieldLabel className="flex items-center gap-1.5 system-sm-regular text-text-secondary data-disabled:text-text-disabled">
                  <Radio<boolean | null> value={false} />
                  {t(($) => $['boolean.false'], { ns: 'common' })}
                </FieldLabel>
              </FieldItem>
            </div>
          </Fieldset>
          <ProviderConfigHelp help={help} url={safeUrl} />
          <FieldError />
        </Field>
      )

    case 'select': {
      const emptyLabel = t(($) => $['dynamicSelect.noData'], { ns: 'common' })

      if (config.multiple) {
        const defaultSelected = Array.isArray(defaultValue) ? defaultValue : EMPTY_SELECT_VALUES
        const selectItems = buildSelectItems(config.options, defaultSelected, renderI18nObject)
        const isEmpty = selectItems.length === 0
        const selectPlaceholder = isEmpty
          ? emptyLabel
          : placeholder || t(($) => $['placeholder.select'], { ns: 'common' })

        return (
          <Field name={config.name} disabled={disabled || isEmpty} validate={validate}>
            <Select<string, true>
              multiple
              items={selectItems}
              defaultValue={defaultSelected}
              onValueChange={(nextValue) => onFieldChange?.(config.name, nextValue)}
            >
              <div className="flex items-center gap-1">
                <SelectLabel>{label}</SelectLabel>
                {config.required && <RequiredMark />}
              </div>
              <SelectTrigger aria-required={config.required || undefined}>
                <SelectValue<string, true>>
                  {(selected) =>
                    selected?.length
                      ? t(($) => $['dynamicSelect.selected'], {
                          ns: 'common',
                          count: selected.length,
                        })
                      : selectPlaceholder
                  }
                </SelectValue>
              </SelectTrigger>
              <SelectContent>
                {selectItems.map((item) => (
                  <SelectItem<string> key={item.value} value={item.value}>
                    <SelectItemText>{item.label}</SelectItemText>
                    <SelectItemIndicator />
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <ProviderConfigHelp help={help} url={safeUrl} />
            <FieldError />
          </Field>
        )
      }

      const defaultSelected =
        typeof defaultValue === 'string' && defaultValue.length > 0 ? defaultValue : null
      const selectItems = buildSelectItems(
        config.options,
        defaultSelected ? [defaultSelected] : EMPTY_SELECT_VALUES,
        renderI18nObject,
      )
      const isEmpty = selectItems.length === 0
      const selectPlaceholder = isEmpty
        ? emptyLabel
        : placeholder || t(($) => $['placeholder.select'], { ns: 'common' })

      return (
        <Field name={config.name} disabled={disabled || isEmpty} validate={validate}>
          <Select<string>
            items={selectItems}
            defaultValue={defaultSelected}
            onValueChange={(nextValue) => onFieldChange?.(config.name, nextValue ?? undefined)}
          >
            <div className="flex items-center gap-1">
              <SelectLabel>{label}</SelectLabel>
              {config.required && <RequiredMark />}
            </div>
            <SelectTrigger aria-required={config.required || undefined}>
              <SelectValue<string> placeholder={selectPlaceholder} />
            </SelectTrigger>
            <SelectContent>
              {selectItems.map((item) => (
                <SelectItem<string> key={item.value} value={item.value}>
                  <SelectItemText>{item.label}</SelectItemText>
                  <SelectItemIndicator />
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <ProviderConfigHelp help={help} url={safeUrl} />
          <FieldError />
        </Field>
      )
    }

    default:
      return assertExhaustiveRenderable(config)
  }
}

export function ProviderConfigFields({
  configs,
  defaultValues,
  secrets,
  onFieldChange,
  disabled = false,
  className,
}: ProviderConfigFieldsProps) {
  if (configs.length === 0) return null

  const initialValues = getInitialProviderConfigValues(configs, defaultValues)

  return (
    <div className={cn('flex flex-col gap-4', className)}>
      {configs.map((config) => (
        <ProviderConfigFieldRow
          key={`${config.name}:${config.type}:${config.type === 'select' ? Boolean(config.multiple) : ''}`}
          config={config}
          defaultValue={initialValues[config.name]}
          secretState={config.type === 'secret-input' ? secrets?.[config.name] : undefined}
          onFieldChange={onFieldChange}
          disabled={disabled}
        />
      ))}
    </div>
  )
}
