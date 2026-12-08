'use client'

import type { FieldProps } from '@langgenius/dify-ui/field'
import type { ReactNode } from 'react'
import type {
  DynamicSelectParams,
  FormSchema,
  SchemaFieldValidate,
  SchemaFormValues,
  TypeWithI18N,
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
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Input } from '@langgenius/dify-ui/input'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { NumberField, NumberFieldGroup, NumberFieldInput } from '@langgenius/dify-ui/number-field'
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
import { useQuery } from '@tanstack/react-query'
import { Fragment, isValidElement, memo, useCallback, useId, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { CheckboxList } from '@/app/components/base/checkbox-list'
import { CopyFeedback } from '@/app/components/base/copy-feedback'
import { secretInputProps } from '@/app/components/base/secret-input/secret-input-props'
import { TextLink } from '@/app/components/base/text-link'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import { triggerPluginDynamicOptionsQueryOptions } from '@/service/trigger-queries'
import { FormTypeEnum } from './types'
import { hasSchemaValue, isSchemaFieldVisible } from './utils'

type SelectOption = {
  label: string
  value: string
}

const WARNING_INPUT_CLASS =
  'border-components-input-border-warning focus:border-components-input-border-warning has-[input:focus]:border-components-input-border-warning'

const getTranslatedContent = (
  content: ReactNode | string | null | undefined | TypeWithI18N<string> | Record<string, string>,
  render: (content: TypeWithI18N<string> | Record<string, string>) => string,
): ReactNode => {
  if (isValidElement(content) || typeof content === 'string') return content
  if (typeof content === 'object' && content !== null)
    return render(content as TypeWithI18N<string>)
  return ''
}

const getTranslatedText = (
  content: ReactNode | string | null | undefined | TypeWithI18N<string> | Record<string, string>,
  render: (content: TypeWithI18N<string> | Record<string, string>) => string,
): string => {
  if (typeof content === 'string') return content
  if (isValidElement(content)) return ''
  if (typeof content === 'object' && content !== null)
    return render(content as TypeWithI18N<string>)
  return ''
}

const getSingleSelectValue = (value: unknown, options: SelectOption[]) => {
  return options.find((option) => option.value === value)?.value ?? null
}

const getSingleSelectLabel = (
  value: unknown,
  options: SelectOption[],
  placeholder: string | undefined,
) => {
  return options.find((option) => option.value === value)?.label ?? placeholder
}

const formatWarningMessage = (warning: string | string[] | undefined): string => {
  if (!warning) return ''
  if (Array.isArray(warning)) return warning.filter(Boolean).join(' ')
  return warning
}

type FieldLabelAccessoriesProps = {
  labelId: string
  required: boolean
  hasCustomLabel: boolean
  tooltip: ReactNode
}

const FieldLabelAccessories = ({
  labelId,
  required,
  hasCustomLabel,
  tooltip,
}: FieldLabelAccessoriesProps) => (
  <>
    {required && !hasCustomLabel && (
      <span aria-hidden="true" className="ms-1 text-text-destructive-secondary">
        *
      </span>
    )}
    {tooltip && (
      <Infotip>
        <InfotipTrigger aria-labelledby={labelId} className="ms-0.5" />
        <InfotipContent aria-labelledby={labelId} className="w-50">
          {tooltip}
        </InfotipContent>
      </Infotip>
    )}
  </>
)

type DynamicSelectControlProps = {
  schema: FormSchema
  dynamicSelectParams?: DynamicSelectParams
  value: unknown
  disabled?: boolean
  labelId: string
  translatedLabel: ReactNode
  translatedPlaceholder: string
  translatedTooltip: ReactNode
  hasCustomLabel: boolean
  labelClassName?: string
  inputContainerClassName?: string
  warningMessage: string
  onValueChange: (name: string, value: unknown) => void
}

const DynamicSelectControl = ({
  schema,
  dynamicSelectParams,
  value,
  disabled,
  labelId,
  translatedLabel,
  translatedPlaceholder,
  translatedTooltip,
  hasCustomLabel,
  labelClassName,
  inputContainerClassName,
  warningMessage,
  onValueChange,
}: DynamicSelectControlProps) => {
  const { t } = useTranslation(['common'])
  const renderI18nObject = useRenderI18nObject()
  const { name, required, multiple = false } = schema

  const {
    data: dynamicOptionsData,
    isLoading: isDynamicOptionsLoading,
    error: dynamicOptionsError,
  } = useQuery(
    triggerPluginDynamicOptionsQueryOptions(
      dynamicSelectParams || {
        plugin_id: '',
        provider: '',
        action: '',
        parameter: '',
        credential_id: '',
      },
      true,
    ),
  )

  const dynamicOptions = useMemo<SelectOption[]>(() => {
    if (!dynamicOptionsData?.options) return []
    return dynamicOptionsData.options.map((option) => ({
      label: getTranslatedText(option.label, renderI18nObject),
      value: option.value,
    }))
  }, [dynamicOptionsData, renderI18nObject])

  const placeholder = isDynamicOptionsLoading
    ? t(($) => $['dynamicSelect.loading'], { ns: 'common' })
    : translatedPlaceholder
  const noticeTitle = dynamicOptionsError
    ? t(($) => $['dynamicSelect.error'], { ns: 'common' })
    : !dynamicOptions.length
      ? t(($) => $['dynamicSelect.noData'], { ns: 'common' })
      : null
  const selectDisabled = disabled || isDynamicOptionsLoading

  const selectBody = (
    <>
      <div className={cn('flex items-center', labelClassName)}>
        <SelectLabel
          className={cn('inline p-0 text-inherit [font:inherit]', hasCustomLabel && 'w-full')}
        >
          <span id={labelId}>{translatedLabel || name}</span>
        </SelectLabel>
        <FieldLabelAccessories
          labelId={labelId}
          required={required}
          hasCustomLabel={hasCustomLabel}
          tooltip={translatedTooltip}
        />
      </div>
      <div className={cn(inputContainerClassName)}>
        <SelectTrigger aria-required={required || undefined}>
          {multiple ? (
            <SelectValue<string, true> placeholder={placeholder}>
              {(selectedValue) =>
                selectedValue?.length
                  ? t(($) => $['dynamicSelect.selected'], {
                      ns: 'common',
                      count: selectedValue.length,
                    })
                  : placeholder
              }
            </SelectValue>
          ) : (
            <SelectValue<string> placeholder={placeholder}>
              {(nextValue) => getSingleSelectLabel(nextValue, dynamicOptions, placeholder)}
            </SelectValue>
          )}
        </SelectTrigger>
        <SelectContent className="bg-components-panel-bg-blur">
          {noticeTitle && (
            <div
              className={cn(
                'flex h-5.5 items-center px-3 system-xs-medium-uppercase text-text-tertiary',
                dynamicOptionsError && 'text-text-destructive-secondary',
              )}
            >
              {noticeTitle}
            </div>
          )}
          {dynamicOptions.map((option) => (
            <SelectItem key={option.value} value={option.value}>
              <SelectItemText>{option.label}</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          ))}
        </SelectContent>
        <FieldError />
        {warningMessage && (
          <div className="mt-1 py-0.5 body-xs-regular text-text-warning">{warningMessage}</div>
        )}
      </div>
    </>
  )

  return multiple ? (
    <Select<string, true>
      multiple
      items={dynamicOptions}
      value={Array.isArray(value) ? (value as string[]) : []}
      disabled={selectDisabled}
      onValueChange={(next) => onValueChange(name, next)}
    >
      {selectBody}
    </Select>
  ) : (
    <Select<string>
      items={dynamicOptions}
      value={getSingleSelectValue(value, dynamicOptions)}
      disabled={selectDisabled}
      onValueChange={(next) => {
        if (next == null) return
        onValueChange(name, next)
      }}
    >
      {selectBody}
    </Select>
  )
}

type SchemaFieldRowProps = {
  schema: FormSchema
  values: SchemaFormValues
  onValueChange: (name: string, value: unknown) => void
  disabled?: boolean
  fieldClassName?: string
  labelClassName?: string
  inputContainerClassName?: string
  inputClassName?: string
  validateField?: SchemaFieldValidate
  validationMode?: FieldProps['validationMode']
  trimRequiredStrings?: boolean
  warningMessage: string
}

const SchemaFieldRow = memo(
  ({
    schema,
    values,
    onValueChange,
    disabled: propsDisabled,
    fieldClassName,
    labelClassName,
    inputContainerClassName,
    inputClassName,
    validateField,
    validationMode,
    trimRequiredStrings = false,
    warningMessage,
  }: SchemaFieldRowProps) => {
    const renderI18nObject = useRenderI18nObject()
    const { t } = useTranslation(['common'])
    const labelId = useId()
    const {
      name,
      label,
      required,
      placeholder,
      options,
      labelClassName: schemaLabelClassName,
      fieldClassName: schemaFieldClassName,
      disabled: schemaDisabled,
      type: formItemType,
      dynamicSelectParams,
      multiple = false,
      tooltip,
      showCopy,
      description,
      url,
      help,
    } = schema

    const disabled = propsDisabled || schemaDisabled
    const hasCustomLabel = isValidElement(label)
    const value = values[name]
    const stringValue = typeof value === 'string' ? value : undefined
    const booleanValue = typeof value === 'boolean' ? value : undefined

    const translatedLabel = useMemo(
      () => getTranslatedContent(label, renderI18nObject),
      [label, renderI18nObject],
    )
    const translatedLabelText = useMemo(
      () => getTranslatedText(label, renderI18nObject),
      [label, renderI18nObject],
    )
    const translatedPlaceholder = useMemo(() => {
      const resolved = getTranslatedText(placeholder, renderI18nObject)
      return resolved || t(($) => $['placeholder.input'], { ns: 'common' })
    }, [placeholder, renderI18nObject, t])
    const translatedTooltip = useMemo(
      () => getTranslatedContent(tooltip, renderI18nObject),
      [tooltip, renderI18nObject],
    )
    const translatedDescription = useMemo(
      () => getTranslatedContent(description, renderI18nObject),
      [description, renderI18nObject],
    )
    const translatedHelp = useMemo(
      () => getTranslatedContent(help, renderI18nObject),
      [help, renderI18nObject],
    )

    const resolvedOptions = useMemo<SelectOption[]>(() => {
      if (!options?.length) return []
      return options
        .filter((option) => isSchemaFieldVisible(option, values))
        .map((option) => ({
          label: getTranslatedText(option.label, renderI18nObject),
          value: option.value,
        }))
    }, [options, renderI18nObject, values])

    const runValidate = useCallback<NonNullable<FieldProps['validate']>>(
      (fieldValue) => {
        const candidateValue = fieldValue === undefined ? value : fieldValue
        if (validateField) {
          const customError = validateField(schema, candidateValue, values)
          if (customError !== undefined) return customError
        }
        if (required && !hasSchemaValue(candidateValue, { trimStrings: trimRequiredStrings })) {
          return t(($) => $['errorMsg.fieldRequired'], {
            ns: 'common',
            field: translatedLabelText || name,
          })
        }
        return null
      },
      [
        name,
        required,
        schema,
        t,
        translatedLabelText,
        trimRequiredStrings,
        validateField,
        value,
        values,
      ],
    )

    const mergedFieldClassName = cn(fieldClassName, schemaFieldClassName)
    const mergedLabelClassName = cn(
      'flex items-center system-sm-medium text-text-secondary',
      labelClassName,
      schemaLabelClassName,
    )
    const warningInputClassName = warningMessage ? WARNING_INPUT_CLASS : undefined

    const footerContent = (
      <>
        {description && (
          <FieldDescription className="mt-2">{translatedDescription}</FieldDescription>
        )}
        {url && (
          <TextLink className="mt-2 block body-xs-regular break-all" href={url} target="_blank">
            {translatedHelp}
          </TextLink>
        )}
      </>
    )

    if (formItemType === FormTypeEnum.textInput || formItemType === FormTypeEnum.secretInput) {
      const isSecret = formItemType === FormTypeEnum.secretInput
      const inputProps = {
        value: stringValue ?? '',
        onValueChange: (nextValue: string) => onValueChange(name, nextValue),
        disabled,
        placeholder: translatedPlaceholder,
        'aria-required': required || undefined,
        ...(isSecret ? secretInputProps : {}),
      }
      return (
        <Field
          name={name}
          disabled={disabled}
          validate={runValidate}
          validationMode={validationMode}
          className={mergedFieldClassName}
        >
          <div className={mergedLabelClassName}>
            <FieldLabel
              className={cn('p-0 text-inherit [font:inherit]', hasCustomLabel && 'w-full')}
            >
              <span id={labelId}>{translatedLabel || name}</span>
            </FieldLabel>
            <FieldLabelAccessories
              labelId={labelId}
              required={required}
              hasCustomLabel={hasCustomLabel}
              tooltip={translatedTooltip}
            />
          </div>
          <div className={cn(inputContainerClassName)}>
            {showCopy ? (
              <InputGroup className={cn(inputClassName, warningInputClassName)}>
                <InputGroupInput {...inputProps} />
                <InputGroupAddon align="inline-end" className="pe-0.5">
                  <CopyFeedback content={stringValue ?? ''} className="hover:bg-transparent" />
                </InputGroupAddon>
              </InputGroup>
            ) : (
              <Input {...inputProps} className={cn(inputClassName, warningInputClassName)} />
            )}
            <FieldError />
            {warningMessage && (
              <div className="mt-1 py-0.5 body-xs-regular text-text-warning">{warningMessage}</div>
            )}
          </div>
          {footerContent}
        </Field>
      )
    }

    if (formItemType === FormTypeEnum.textNumber) {
      const numericValue =
        value == null || value === '' || Number.isNaN(Number(value)) ? null : Number(value)
      return (
        <Field
          name={name}
          disabled={disabled}
          validate={runValidate}
          validationMode={validationMode}
          className={mergedFieldClassName}
        >
          <div className={mergedLabelClassName}>
            <FieldLabel
              className={cn('p-0 text-inherit [font:inherit]', hasCustomLabel && 'w-full')}
            >
              <span id={labelId}>{translatedLabel || name}</span>
            </FieldLabel>
            <FieldLabelAccessories
              labelId={labelId}
              required={required}
              hasCustomLabel={hasCustomLabel}
              tooltip={translatedTooltip}
            />
          </div>
          <div className={cn(inputContainerClassName)}>
            <NumberField
              step="any"
              value={numericValue}
              disabled={disabled}
              onValueChange={(nextValue) => onValueChange(name, nextValue)}
            >
              <NumberFieldGroup className={cn(inputClassName, warningInputClassName)}>
                <NumberFieldInput
                  aria-required={required || undefined}
                  placeholder={translatedPlaceholder}
                />
                {showCopy && (
                  <CopyFeedback
                    content={numericValue == null ? '' : String(numericValue)}
                    className="me-0.5 shrink-0 self-center hover:bg-transparent"
                  />
                )}
              </NumberFieldGroup>
            </NumberField>
            <FieldError />
            {warningMessage && (
              <div className="mt-1 py-0.5 body-xs-regular text-text-warning">{warningMessage}</div>
            )}
          </div>
          {footerContent}
        </Field>
      )
    }

    if (formItemType === FormTypeEnum.dynamicSelect) {
      return (
        <Field
          name={name}
          disabled={disabled}
          validate={runValidate}
          validationMode={validationMode}
          className={mergedFieldClassName}
        >
          <DynamicSelectControl
            schema={schema}
            dynamicSelectParams={dynamicSelectParams}
            value={value}
            disabled={disabled}
            labelId={labelId}
            translatedLabel={translatedLabel}
            translatedPlaceholder={translatedPlaceholder}
            translatedTooltip={translatedTooltip}
            hasCustomLabel={hasCustomLabel}
            labelClassName={mergedLabelClassName}
            inputContainerClassName={inputContainerClassName}
            warningMessage={warningMessage}
            onValueChange={onValueChange}
          />
          {footerContent}
        </Field>
      )
    }

    if (formItemType === FormTypeEnum.select) {
      const selectBody = (
        <>
          <div className={mergedLabelClassName}>
            <SelectLabel
              className={cn('inline p-0 text-inherit [font:inherit]', hasCustomLabel && 'w-full')}
            >
              <span id={labelId}>{translatedLabel || name}</span>
            </SelectLabel>
            <FieldLabelAccessories
              labelId={labelId}
              required={required}
              hasCustomLabel={hasCustomLabel}
              tooltip={translatedTooltip}
            />
          </div>
          <div className={cn(inputContainerClassName)}>
            <SelectTrigger aria-required={required || undefined}>
              {multiple ? (
                <SelectValue<string, true> placeholder={translatedPlaceholder}>
                  {(selectedValue) =>
                    selectedValue?.length
                      ? t(($) => $['dynamicSelect.selected'], {
                          ns: 'common',
                          count: selectedValue.length,
                        })
                      : translatedPlaceholder
                  }
                </SelectValue>
              ) : (
                <SelectValue<string> placeholder={translatedPlaceholder}>
                  {(nextValue) =>
                    getSingleSelectLabel(nextValue, resolvedOptions, translatedPlaceholder)
                  }
                </SelectValue>
              )}
            </SelectTrigger>
            <SelectContent className="max-h-80 bg-components-panel-bg-blur">
              {resolvedOptions.map((option) => (
                <SelectItem key={option.value} value={option.value}>
                  <SelectItemText>{option.label}</SelectItemText>
                  <SelectItemIndicator />
                </SelectItem>
              ))}
            </SelectContent>
            <FieldError />
            {warningMessage && (
              <div className="mt-1 py-0.5 body-xs-regular text-text-warning">{warningMessage}</div>
            )}
          </div>
        </>
      )

      return (
        <Field
          name={name}
          disabled={disabled}
          validate={runValidate}
          validationMode={validationMode}
          className={mergedFieldClassName}
        >
          {multiple ? (
            <Select<string, true>
              multiple
              items={resolvedOptions}
              value={Array.isArray(value) ? (value as string[]) : []}
              disabled={disabled}
              onValueChange={(next) => onValueChange(name, next)}
            >
              {selectBody}
            </Select>
          ) : (
            <Select<string>
              items={resolvedOptions}
              value={getSingleSelectValue(value, resolvedOptions)}
              disabled={disabled}
              onValueChange={(next) => {
                if (next == null) return
                onValueChange(name, next)
              }}
            >
              {selectBody}
            </Select>
          )}
          {footerContent}
        </Field>
      )
    }

    if (formItemType === FormTypeEnum.checkbox) {
      return (
        <div className={cn('grid min-w-0 gap-1', mergedFieldClassName)}>
          <div className={mergedLabelClassName}>
            <span id={labelId} className={hasCustomLabel ? 'w-full' : undefined}>
              {translatedLabel || name}
            </span>
            <FieldLabelAccessories
              labelId={labelId}
              required={required}
              hasCustomLabel={hasCustomLabel}
              tooltip={translatedTooltip}
            />
          </div>
          <div className={cn(inputContainerClassName)}>
            <CheckboxList
              aria-labelledby={labelId}
              name={name}
              disabled={disabled}
              title={name}
              value={Array.isArray(value) ? (value as string[]) : []}
              onChange={(nextValue) => onValueChange(name, nextValue)}
              options={resolvedOptions}
              maxHeight="200px"
              validate={runValidate}
              validationMode={validationMode}
            />
            {warningMessage && (
              <div className="mt-1 py-0.5 body-xs-regular text-text-warning">{warningMessage}</div>
            )}
          </div>
          {description && (
            <div className="mt-2 py-0.5 body-xs-regular text-text-tertiary">
              {translatedDescription}
            </div>
          )}
          {url && (
            <TextLink className="mt-2 block body-xs-regular break-all" href={url} target="_blank">
              {translatedHelp}
            </TextLink>
          )}
        </div>
      )
    }

    if (formItemType === FormTypeEnum.radio) {
      return (
        <Field
          name={name}
          disabled={disabled}
          validate={runValidate}
          validationMode={validationMode}
          className={mergedFieldClassName}
        >
          <div className={mergedLabelClassName}>
            <span id={labelId} className={hasCustomLabel ? 'w-full' : undefined}>
              {translatedLabel || name}
            </span>
            <FieldLabelAccessories
              labelId={labelId}
              required={required}
              hasCustomLabel={hasCustomLabel}
              tooltip={translatedTooltip}
            />
          </div>
          <div className={cn(inputContainerClassName)}>
            <Fieldset
              render={
                <RadioGroup
                  aria-labelledby={labelId}
                  aria-required={required || undefined}
                  value={stringValue}
                  onValueChange={(optionValue) => onValueChange(name, optionValue)}
                  className={cn(resolvedOptions.length >= 3 && 'flex-col items-stretch')}
                />
              }
            >
              <FieldsetLegend className="sr-only">{translatedLabelText || name}</FieldsetLegend>
              {resolvedOptions.map((option) => (
                <FieldItem
                  key={option.value}
                  className={cn('min-w-0', resolvedOptions.length < 3 && 'flex-1 grow')}
                >
                  <FieldLabel
                    className={cn(
                      'flex h-8 w-full cursor-pointer items-center justify-center gap-2 rounded-lg border border-components-option-card-option-border bg-components-option-card-option-bg p-2 system-sm-regular text-text-secondary has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-components-input-border-active',
                      value === option.value &&
                        'border-components-option-card-option-selected-border bg-components-option-card-option-selected-bg text-text-primary shadow-xs',
                      disabled && 'cursor-not-allowed opacity-50',
                      inputClassName,
                    )}
                  >
                    {schema.showRadioUI ? (
                      <Radio className="me-2" value={option.value} disabled={disabled} />
                    ) : (
                      <Radio className="sr-only" value={option.value} disabled={disabled} />
                    )}
                    {option.label}
                  </FieldLabel>
                </FieldItem>
              ))}
            </Fieldset>
            <FieldError />
            {warningMessage && (
              <div className="mt-1 py-0.5 body-xs-regular text-text-warning">{warningMessage}</div>
            )}
          </div>
          {footerContent}
        </Field>
      )
    }

    if (formItemType === FormTypeEnum.boolean) {
      return (
        <Field
          name={name}
          disabled={disabled}
          validate={runValidate}
          validationMode={validationMode}
          className={mergedFieldClassName}
        >
          <div className={mergedLabelClassName}>
            <span id={labelId} className={hasCustomLabel ? 'w-full' : undefined}>
              {translatedLabel || name}
            </span>
            <FieldLabelAccessories
              labelId={labelId}
              required={required}
              hasCustomLabel={hasCustomLabel}
              tooltip={translatedTooltip}
            />
          </div>
          <div className={cn(inputContainerClassName)}>
            <Fieldset
              render={
                <RadioGroup<boolean>
                  aria-labelledby={labelId}
                  aria-required={required || undefined}
                  className="w-fit gap-3"
                  value={booleanValue}
                  onValueChange={(nextValue) => onValueChange(name, nextValue)}
                />
              }
            >
              <FieldsetLegend className="sr-only">{translatedLabelText || name}</FieldsetLegend>
              <FieldItem>
                <FieldLabel className="flex cursor-pointer items-center gap-1.5 system-sm-regular text-text-secondary">
                  <Radio value={true} disabled={disabled} />
                  True
                </FieldLabel>
              </FieldItem>
              <FieldItem>
                <FieldLabel className="flex cursor-pointer items-center gap-1.5 system-sm-regular text-text-secondary">
                  <Radio value={false} disabled={disabled} />
                  False
                </FieldLabel>
              </FieldItem>
            </Fieldset>
            <FieldError />
            {warningMessage && (
              <div className="mt-1 py-0.5 body-xs-regular text-text-warning">{warningMessage}</div>
            )}
          </div>
          {footerContent}
        </Field>
      )
    }

    return null
  },
)

export type SchemaFormFieldsProps = {
  schemas: readonly FormSchema[]
  values: SchemaFormValues
  onValueChange: (name: string, value: unknown) => void
  disabled?: boolean
  fieldClassName?: string
  labelClassName?: string
  inputContainerClassName?: string
  inputClassName?: string
  validateField?: SchemaFieldValidate
  validationMode?: FieldProps['validationMode']
  trimRequiredStrings?: boolean
  fieldWarnings?: Record<string, string | string[] | undefined>
  renderAfterField?: (schema: FormSchema) => ReactNode
}

export function SchemaFormFields({
  schemas,
  values,
  onValueChange,
  disabled,
  fieldClassName,
  labelClassName,
  inputContainerClassName,
  inputClassName,
  validateField,
  validationMode,
  trimRequiredStrings,
  fieldWarnings,
  renderAfterField,
}: SchemaFormFieldsProps) {
  if (!schemas.length) return null

  return (
    <>
      {schemas.map((schema) => {
        if (!isSchemaFieldVisible(schema, values)) return null

        return (
          <Fragment key={schema.name}>
            <SchemaFieldRow
              schema={schema}
              values={values}
              onValueChange={onValueChange}
              disabled={disabled}
              fieldClassName={fieldClassName}
              labelClassName={labelClassName}
              inputContainerClassName={inputContainerClassName}
              inputClassName={inputClassName}
              validateField={validateField}
              validationMode={validationMode}
              trimRequiredStrings={trimRequiredStrings}
              warningMessage={formatWarningMessage(fieldWarnings?.[schema.name])}
            />
            {renderAfterField?.(schema)}
          </Fragment>
        )
      })}
    </>
  )
}
