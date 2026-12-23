'use client'

import type { ReactNode } from 'react'
import type {
  DatasourceParameters,
  DatasourceParameterSchema,
  DatasourceParameterValue,
} from './datasource-parameter-model'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { Switch } from '@langgenius/dify-ui/switch'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  datasourceParameterDefaults,
  invalidDatasourceParameters,
  localizedDatasourceText,
} from './datasource-parameter-model'

function ParameterLabel({ label, required }: { label: string; required: boolean }) {
  return (
    <>
      {label}
      {required && (
        <span aria-hidden className="ms-0.5 text-text-destructive">
          *
        </span>
      )}
    </>
  )
}

function DatasourceParameterField({
  booleanControl = 'switch',
  disabled,
  parameter,
  showDescription = true,
  value,
  onChange,
}: {
  booleanControl?: 'checkbox' | 'switch'
  disabled: boolean
  parameter: DatasourceParameterSchema
  showDescription?: boolean
  value: DatasourceParameterValue | undefined
  onChange: (value: DatasourceParameterValue | undefined) => void
}) {
  const { i18n, t } = useTranslation(['dataset', 'knowledgeSources'])
  const generatedId = useId()
  const [numberDraft, setNumberDraft] = useState<string>()
  const [touched, setTouched] = useState(false)
  const description = showDescription
    ? localizedDatasourceText(parameter.description, i18n.language, '')
    : ''
  const label =
    parameter.labelTranslationKey === 'rootUrl'
      ? t(($) => $.rootUrl, { ns: 'knowledgeSources' })
      : parameter.labelTranslationKey === 'includeSubpages'
        ? t(($) => $.includeSubpages, { ns: 'knowledgeSources' })
        : parameter.labelTranslationKey === 'maxPages'
          ? t(($) => $.maxPages, { ns: 'knowledgeSources' })
          : localizedDatasourceText(parameter.label, i18n.language, parameter.name)
  const placeholder = parameter.placeholderTranslationKey
    ? t(($) => $.rootUrlPlaceholder, { ns: 'knowledgeSources' })
    : localizedDatasourceText(parameter.placeholder, i18n.language, '')
  const invalid = Boolean(
    (parameter.required && (value === undefined || (typeof value === 'string' && !value.trim()))) ||
    invalidDatasourceParameters([parameter], value === undefined ? {} : { [parameter.name]: value })
      .length,
  )
  const showError = touched && invalid
  const error = showError
    ? parameter.name === 'url' && typeof value === 'string' && value
      ? t(($) => $['validation.invalidHttpUrl'], { ns: 'dataset' })
      : parameter.labelTranslationKey === 'maxPages' &&
          parameter.min !== undefined &&
          parameter.max !== undefined
        ? `${label}: ${parameter.min}–${parameter.max}`
        : t(($) => $.invalidDatasourceParameter, { ns: 'knowledgeSources', parameter: label })
    : undefined
  const numberStep = parameter.integer
    ? 1
    : parameter.precision === undefined
      ? 'any'
      : 10 ** -parameter.precision

  if (parameter.type === 'unsupported')
    return (
      <Field name={parameter.name} className="gap-1.5" invalid={showError}>
        <FieldLabel>
          <ParameterLabel label={label} required={parameter.required} />
        </FieldLabel>
        <FieldDescription>
          {t(($) => $.providerUnavailable, { ns: 'knowledgeSources' })}
        </FieldDescription>
      </Field>
    )

  if (parameter.type === 'boolean' && booleanControl === 'checkbox')
    return (
      <Field name={parameter.name} className="gap-1.5" invalid={showError}>
        <FieldLabel
          htmlFor={generatedId}
          className={cn(
            'relative flex cursor-pointer items-start gap-2 py-0 font-normal',
            disabled && 'cursor-not-allowed',
          )}
        >
          <Checkbox
            id={generatedId}
            className="mt-0.5"
            checked={value === true}
            disabled={disabled}
            onCheckedChange={(checked) => {
              setTouched(true)
              onChange(checked)
            }}
          />
          <span className="flex min-w-0 flex-1 flex-col gap-0.5">
            <span className="system-xs-medium text-text-primary">
              <ParameterLabel label={label} required={parameter.required} />
            </span>
            {description && (
              <span className="body-xs-regular text-text-tertiary">{description}</span>
            )}
          </span>
        </FieldLabel>
        {error && <FieldError match>{error}</FieldError>}
      </Field>
    )

  if (parameter.type === 'boolean')
    return (
      <Field
        name={parameter.name}
        className="gap-1.5 rounded-xl border border-divider-subtle bg-background-default px-3 py-2.5"
        invalid={showError}
      >
        <div className="flex min-h-8 items-start justify-between gap-4">
          <div className="min-w-0 flex-1">
            <FieldLabel htmlFor={generatedId}>
              <ParameterLabel label={label} required={parameter.required} />
            </FieldLabel>
            {description && (
              <FieldDescription className="wrap-break-word">{description}</FieldDescription>
            )}
          </div>
          <Switch
            id={generatedId}
            className="mt-0.5"
            checked={value === true}
            disabled={disabled}
            onCheckedChange={(checked) => {
              setTouched(true)
              onChange(checked)
            }}
          />
        </div>
        {error && <FieldError match>{error}</FieldError>}
      </Field>
    )

  if (parameter.type === 'select') {
    const selectedValue = typeof value === 'string' ? value : null
    return (
      <Field name={parameter.name} className="gap-1.5" invalid={showError}>
        <Select<string | null>
          name={parameter.name}
          disabled={disabled}
          required={parameter.required}
          value={selectedValue}
          onValueChange={(nextValue) => {
            setTouched(true)
            onChange(nextValue ?? undefined)
          }}
        >
          <SelectLabel>
            <ParameterLabel label={label} required={parameter.required} />
          </SelectLabel>
          <SelectTrigger size="lg">
            <SelectValue>
              {parameter.options.find((option) => option.value === selectedValue)
                ? localizedDatasourceText(
                    parameter.options.find((option) => option.value === selectedValue)?.label,
                    i18n.language,
                    selectedValue ?? '—',
                  )
                : '—'}
            </SelectValue>
            <SelectIcon />
          </SelectTrigger>
          <SelectContent>
            {!parameter.required && (
              <SelectItem value={null}>
                <SelectItemText>—</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            )}
            {parameter.options.map((option) => (
              <SelectItem key={option.value} value={option.value}>
                <SelectItemText>
                  {localizedDatasourceText(option.label, i18n.language, option.value)}
                </SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {description && <FieldDescription>{description}</FieldDescription>}
        {error && <FieldError match>{error}</FieldError>}
      </Field>
    )
  }

  return (
    <Field name={parameter.name} className="gap-1.5" invalid={showError}>
      <FieldLabel>
        <ParameterLabel label={label} required={parameter.required} />
      </FieldLabel>
      <Input
        autoComplete="off"
        disabled={disabled}
        inputMode={
          parameter.type === 'number'
            ? parameter.integer || parameter.precision === 0
              ? 'numeric'
              : 'decimal'
            : undefined
        }
        max={parameter.max}
        maxLength={parameter.name === 'url' ? 2048 : undefined}
        min={parameter.min}
        placeholder={placeholder || undefined}
        required={parameter.required}
        step={parameter.type === 'number' ? numberStep : undefined}
        type={parameter.type === 'number' ? 'number' : parameter.name === 'url' ? 'url' : 'text'}
        value={
          parameter.type === 'number' && numberDraft !== undefined
            ? numberDraft
            : value === undefined
              ? ''
              : String(value)
        }
        onValueChange={(nextValue) => {
          setTouched(true)
          if (parameter.type === 'number') {
            setNumberDraft(nextValue)
            const number = Number(nextValue)
            onChange(nextValue && Number.isFinite(number) ? number : undefined)
            return
          }
          onChange(nextValue || undefined)
        }}
        onBlur={() => {
          setTouched(true)
          if (parameter.type === 'number' && numberDraft !== undefined) setNumberDraft(undefined)
        }}
      />
      {description && <FieldDescription>{description}</FieldDescription>}
      {error && <FieldError match>{error}</FieldError>}
    </Field>
  )
}

function DatasourceParameterFieldSkeleton() {
  const { t } = useTranslation(['common'])

  return (
    <div role="status" aria-label={t(($) => $.loading, { ns: 'common' })} className="grid gap-1.5">
      <div className="py-1">
        <SkeletonText className="w-24 system-sm-medium" />
      </div>
      <Skeleton className="h-8 rounded-lg" />
    </div>
  )
}

export function DatasourceParameterForm({
  className,
  columns = 2,
  disabled = false,
  parameters,
  schemas,
  onChange,
}: {
  className?: string
  columns?: 1 | 2
  disabled?: boolean
  parameters: DatasourceParameters
  schemas: DatasourceParameterSchema[]
  onChange: (parameters: DatasourceParameters) => void
}) {
  if (!schemas.length) return null

  return (
    <div
      className={cn(
        'grid grid-cols-1 items-start gap-3',
        columns === 2 && 'sm:grid-cols-2',
        className,
      )}
    >
      {schemas.map((parameter) => (
        <DatasourceParameterField
          key={parameter.name}
          disabled={disabled}
          parameter={parameter}
          value={parameters[parameter.name]}
          onChange={(value) => {
            const next = { ...parameters }
            if (value === undefined) delete next[parameter.name]
            else next[parameter.name] = value
            onChange(next)
          }}
        />
      ))}
    </div>
  )
}

export function WebsiteDatasourceParameterForm({
  additionalPrimaryField,
  disabled = false,
  loading = false,
  parameters,
  schemas,
  primaryFallback,
  onChange,
}: {
  additionalPrimaryField?: ReactNode
  disabled?: boolean
  /** Keeps the place of the root URL and the crawl options until the schemas arrive. */
  loading?: boolean
  parameters: DatasourceParameters
  /**
   * Shown next to `additionalPrimaryField` while the schemas are unavailable. Rendering it here
   * keeps that field mounted, and focused, when the schemas arrive.
   */
  primaryFallback?: ReactNode
  schemas: DatasourceParameterSchema[]
  onChange: (parameters: DatasourceParameters) => void
}) {
  const { t } = useTranslation(['dataset', 'knowledgeSources'])
  const [optionsOpen, setOptionsOpen] = useState(false)
  const primarySchemas = schemas.filter((schema) => schema.required)
  const optionSchemas = schemas.filter((schema) => !schema.required)
  const optionDefaults = datasourceParameterDefaults(optionSchemas)
  const usingDefaultOptions = optionSchemas.every(
    (schema) => parameters[schema.name] === optionDefaults[schema.name],
  )
  const resetOptions = () => {
    const next = { ...parameters }
    optionSchemas.forEach((schema) => delete next[schema.name])
    onChange({ ...next, ...optionDefaults })
  }

  if (!schemas.length && !primaryFallback && !loading) return null

  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-1 items-start gap-3 sm:grid-cols-2">
        {additionalPrimaryField}
        {primarySchemas.map((parameter) => (
          <DatasourceParameterField
            key={parameter.name}
            disabled={disabled}
            parameter={parameter}
            showDescription={false}
            value={parameters[parameter.name]}
            onChange={(value) => {
              const next = { ...parameters }
              if (value === undefined) delete next[parameter.name]
              else next[parameter.name] = value
              onChange(next)
            }}
          />
        ))}
        {loading && <DatasourceParameterFieldSkeleton />}
        {primaryFallback}
      </div>
      {(loading || optionSchemas.length > 0) && (
        <Collapsible
          open={optionsOpen}
          disabled={loading}
          className="rounded-lg border border-divider-subtle bg-background-default"
          onOpenChange={setOptionsOpen}
        >
          <div
            className={cn(
              'flex h-10 items-center transition-colors hover:bg-components-panel-on-panel-item-bg-hover',
              optionsOpen ? 'rounded-t-lg' : 'rounded-lg',
            )}
          >
            <CollapsibleTrigger className="group flex h-full min-w-0 flex-1 touch-manipulation items-center justify-start gap-2 rounded-lg px-3 text-start system-sm-medium text-text-secondary select-none hover:text-text-primary data-panel-open:text-text-primary">
              <span
                aria-hidden
                className="i-ri-arrow-right-s-line size-4 shrink-0 text-text-tertiary transition-transform group-data-panel-open:rotate-90 motion-reduce:transition-none"
              />
              <span className="truncate">
                {t(($) => $.crawlOptions, { ns: 'knowledgeSources' })}
              </span>
              {!loading && !optionsOpen && usingDefaultOptions && (
                <span aria-hidden className="ms-auto shrink-0 system-xs-regular text-text-tertiary">
                  {t(($) => $.usingDefaults, { ns: 'knowledgeSources' })}
                </span>
              )}
            </CollapsibleTrigger>
            {optionsOpen && (
              <Button
                className="me-2"
                disabled={disabled}
                size="sm"
                variant="tertiary"
                onClick={resetOptions}
              >
                {t(($) => $.resetToDefaults, { ns: 'knowledgeSources' })}
              </Button>
            )}
          </div>
          <CollapsiblePanel>
            <div className="grid grid-cols-1 items-start gap-x-3 gap-y-4 border-t border-divider-subtle bg-background-default p-3 sm:grid-cols-2">
              {optionSchemas.map((parameter) => (
                <DatasourceParameterField
                  key={parameter.name}
                  booleanControl="checkbox"
                  disabled={disabled}
                  parameter={parameter}
                  showDescription={parameter.type === 'boolean'}
                  value={parameters[parameter.name]}
                  onChange={(value) => {
                    const next = { ...parameters }
                    if (value === undefined) delete next[parameter.name]
                    else next[parameter.name] = value
                    onChange(next)
                  }}
                />
              ))}
            </div>
          </CollapsiblePanel>
        </Collapsible>
      )}
    </div>
  )
}
