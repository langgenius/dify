import type { ConversationItem, FormField } from '../../types'
import type { FormValidationError } from './values'
import type { FileUpload } from '@/app/components/base/features/types'
import type { SupportUploadFileTypes } from '@/app/components/workflow/types'
import type { TransferMethod } from '@/types/app'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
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
import { Textarea } from '@langgenius/dify-ui/textarea'
import { memo, useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { MAX_FILE_UPLOAD_LIMIT } from '@/app/components/base/file-uploader/constants'
import FileUploaderInAttachmentWrapper from '@/app/components/base/file-uploader/file-uploader-in-attachment'
import { useWorkflowAppSelector as useStore } from '@/app/components/workflow-app/store/workflow'
import { FILE_FIELD_TYPES, toFileEntities } from '../../form-files'
import { useDifyBuilderLocale } from '../../i18n/use-builder-locale'
import { useBuilderText } from '../../i18n/use-builder-text'
import {
  DEFAULT_ALLOWED_FILE_EXTENSIONS,
  DEFAULT_ALLOWED_FILE_TYPES,
  DEFAULT_ALLOWED_FILE_UPLOAD_METHODS,
  EMPTY_FORM_FIELDS,
  FILE_TYPE_VALUES,
  FILE_UPLOAD_METHOD_VALUES,
  getFormActionPayload,
  initialFormValues,
  MULTI_FILE_FIELD_TYPES,
  prepareFormValues,
} from './values'

const formatInitialStringValue = (rawValue: unknown) => {
  if (typeof rawValue === 'string' || typeof rawValue === 'number') return String(rawValue)
  if (rawValue == null) return ''
  return JSON.stringify(rawValue)
}

const normalizeControlValue = (field: FormField, value: unknown): unknown => {
  if (field.type === 'bool' || field.type === 'checkbox')
    return value === true || value === 'on' || value === 'true'
  if (field.type === 'select') return value == null ? '' : String(value)
  return value
}

export const InteractionForm = memo(
  ({
    actionId: providedActionId,
    item,
    busy,
    formId,
    onSubmit,
  }: {
    actionId?: string
    item: Extract<ConversationItem, { kind: 'form' }>
    busy: boolean
    formId?: string
    onSubmit?: (payload: Record<string, unknown>) => void
  }) => {
    const locale = useDifyBuilderLocale()
    const { t } = useTranslation(['common', 'difyBuilder'], {
      lng: locale,
    })
    const { renderText } = useBuilderText()
    const fileUploadConfig = useStore((state) => state.fileUploadConfig)
    const errorId = useId()
    const fields = item.payload.fields ?? EMPTY_FORM_FIELDS
    const initialValues = useMemo(
      () => initialFormValues(fields, item.payload.values),
      [fields, item.payload.values],
    )
    // FileUploaderInAttachmentWrapper is not a native form control, so only file fields stay in state.
    const [fileValues, setFileValues] = useState<Record<string, unknown>>(() => {
      const initialFiles: Record<string, unknown> = {}
      fields.forEach((field) => {
        if (FILE_FIELD_TYPES.has(field.type) && field.key in initialValues)
          initialFiles[field.key] = initialValues[field.key]
      })
      return initialFiles
    })
    const [fileErrors, setFileErrors] = useState<Record<string, FormValidationError>>({})
    const actionId =
      providedActionId ??
      (item.payload.variant === 'build_requirements'
        ? 'submit_requirements'
        : item.payload.variant === 'edit_rules'
          ? 'submit_edit_rules'
          : 'provide_testdata')
    const frozen = busy || item.payload.frozen === true
    const category = t(($) => $['cardCategory.form'], { ns: 'difyBuilder' })
    const fileConfigs = useMemo(
      () =>
        new Map<string, FileUpload>(
          fields
            .filter((field) => FILE_FIELD_TYPES.has(field.type))
            .map((field) => {
              const configuredFileTypes = (field.allowed_file_types ?? []).filter(
                (type): type is SupportUploadFileTypes => FILE_TYPE_VALUES.has(type),
              )
              const configuredUploadMethods = (field.allowed_file_upload_methods ?? []).filter(
                (method): method is TransferMethod => FILE_UPLOAD_METHOD_VALUES.has(method),
              )
              return [
                field.key,
                {
                  allowed_file_types:
                    configuredFileTypes.length > 0
                      ? configuredFileTypes
                      : DEFAULT_ALLOWED_FILE_TYPES,
                  allowed_file_extensions:
                    configuredFileTypes.length > 0
                      ? (field.allowed_file_extensions ?? [])
                      : DEFAULT_ALLOWED_FILE_EXTENSIONS,
                  allowed_file_upload_methods:
                    configuredUploadMethods.length > 0
                      ? configuredUploadMethods
                      : DEFAULT_ALLOWED_FILE_UPLOAD_METHODS,
                  number_limits: MULTI_FILE_FIELD_TYPES.has(field.type)
                    ? (field.number_limits ??
                      field.max_length ??
                      fileUploadConfig?.workflow_file_upload_limit ??
                      MAX_FILE_UPLOAD_LIMIT)
                    : 1,
                  fileUploadConfig,
                },
              ]
            }),
        ),
      [fields, fileUploadConfig],
    )

    const validationMessage = (field: FormField, error: FormValidationError) => {
      if (error === 'file-upload-failed')
        return t(($) => $['fileUploader.uploadFromComputerUploadError'], { ns: 'common' })
      if (error === 'file-upload-pending')
        return t(($) => $['validation.fileUploadPending'], { ns: 'difyBuilder' })
      if (error === 'required')
        return t(($) => $['validation.fieldRequired'], {
          ns: 'difyBuilder',
          field: renderText(field.label),
        })
      if (error === 'invalid-json-object')
        return `${renderText(field.label)}: ${t(($) => $['validation.invalidJsonObject'], { ns: 'difyBuilder' })}`
      if (error === 'invalid-json')
        return t(($) => $['validation.invalidJson'], {
          ns: 'difyBuilder',
          field: renderText(field.label),
        })
      if (error === 'invalid-number')
        return t(($) => $['validation.invalidNumber'], {
          ns: 'difyBuilder',
        })
      if (error === 'invalid-option')
        return t(($) => $['validation.invalidOption'], { ns: 'difyBuilder' })
      if (error === 'max-files')
        return t(($) => $['validation.maxFiles'], {
          ns: 'difyBuilder',
          limit: field.number_limits ?? field.max_length ?? 1,
        })
      if (error === 'max-length')
        return t(($) => $['validation.maxLength'], {
          ns: 'difyBuilder',
          limit: field.max_length ?? 0,
        })
      return t(($) => $['validation.invalidValue'], { ns: 'difyBuilder' })
    }

    const validateField = (field: FormField, rawValue: unknown) => {
      const normalized = normalizeControlValue(field, rawValue)
      const { errors } = prepareFormValues([field], {
        [field.key]: normalized,
      })
      const error = errors[field.key]
      if (!error) return null
      // Native `required` constraint already triggers `FieldError match="valueMissing"`.
      if (
        error === 'required' &&
        (rawValue === '' ||
          rawValue == null ||
          ((field.type === 'bool' || field.type === 'checkbox') && normalized !== true))
      )
        return null
      return validationMessage(field, error)
    }

    const handleFormSubmit = (formValues: Record<string, unknown>) => {
      if (frozen) return
      const mergedValues: Record<string, unknown> = {}
      fields.forEach((field) => {
        mergedValues[field.key] = FILE_FIELD_TYPES.has(field.type)
          ? fileValues[field.key]
          : normalizeControlValue(field, formValues[field.key])
      })
      const prepared = prepareFormValues(fields, mergedValues)
      if (!prepared.valid) {
        const nextFileErrors: Record<string, FormValidationError> = {}
        fields.forEach((field) => {
          if (FILE_FIELD_TYPES.has(field.type) && prepared.errors[field.key])
            nextFileErrors[field.key] = prepared.errors[field.key]!
        })
        setFileErrors(nextFileErrors)
        return
      }
      setFileErrors({})
      onSubmit?.(getFormActionPayload(actionId, fields, prepared.preparedValues))
    }

    const updateFileField = (field: FormField, nextValue: unknown) => {
      setFileValues((current) => ({ ...current, [field.key]: nextValue }))
      setFileErrors((current) => {
        if (!(field.key in current)) return current
        const { errors } = prepareFormValues([field], { [field.key]: nextValue })
        const nextError = errors[field.key]
        if (nextError) return { ...current, [field.key]: nextError }
        const { [field.key]: _cleared, ...rest } = current
        return rest
      })
    }

    return (
      <Form<Record<string, unknown>>
        id={formId}
        aria-label={category}
        className="flex min-w-0 flex-col gap-3 wrap-anywhere"
        onFormSubmit={handleFormSubmit}
      >
        {fields.map((field, index) => {
          const fieldErrorId = `${errorId}-${index}-error`
          const labelContent = (
            <>
              {renderText(field.label)}
              {field.type === 'number' && field.unit ? ` (${field.unit})` : null}
              {field.required && <span aria-hidden> *</span>}
            </>
          )

          if (field.type === 'bool' || field.type === 'checkbox') {
            return (
              <Field
                key={field.key}
                className="grid-cols-1"
                name={field.key}
                disabled={frozen}
                validationMode="onChange"
                validate={(value) => validateField(field, value)}
              >
                <FieldLabel className="flex max-w-full items-center gap-2">
                  <Checkbox
                    name={field.key}
                    defaultChecked={initialValues[field.key] === true}
                    disabled={frozen}
                    required={field.required}
                  />
                  <span className="min-w-0">{labelContent}</span>
                </FieldLabel>
                <FieldError match="valueMissing" role="alert">
                  {validationMessage(field, 'required')}
                </FieldError>
                <FieldError match="customError" role="alert" />
                {field.hint && <FieldDescription>{renderText(field.hint)}</FieldDescription>}
              </Field>
            )
          }

          if (FILE_FIELD_TYPES.has(field.type)) {
            const files = toFileEntities(fileValues[field.key])
            const validationError = fileErrors[field.key]
            return (
              <Fieldset
                key={field.key}
                aria-label={renderText(field.label)}
                aria-required={field.required || undefined}
                aria-invalid={validationError ? true : undefined}
                aria-describedby={validationError ? fieldErrorId : undefined}
                disabled={frozen}
              >
                <FieldsetLegend className="mb-1 max-w-full system-xs-medium text-text-secondary">
                  {renderText(field.label)}
                  {field.required && <span aria-hidden> *</span>}
                </FieldsetLegend>
                <FileUploaderInAttachmentWrapper
                  value={files}
                  isDisabled={frozen}
                  fileConfig={fileConfigs.get(field.key)!}
                  onChange={(nextFiles) =>
                    updateFileField(
                      field,
                      MULTI_FILE_FIELD_TYPES.has(field.type) ? nextFiles : nextFiles[0],
                    )
                  }
                />
                {validationError && (
                  <span
                    id={fieldErrorId}
                    role="alert"
                    className="mt-1 block system-xs-regular text-text-destructive"
                  >
                    {validationMessage(field, validationError)}
                  </span>
                )}
              </Fieldset>
            )
          }

          const initialStringValue = formatInitialStringValue(initialValues[field.key])

          if (field.type === 'select') {
            const emptyOptionLabel =
              renderText(field.placeholder) || t(($) => $['operation.clear'], { ns: 'common' })
            return (
              <Field
                key={field.key}
                className="grid-cols-1"
                name={field.key}
                disabled={frozen}
                validationMode="onChange"
                validate={(value) => validateField(field, value)}
              >
                <Select<string>
                  name={field.key}
                  defaultValue={initialStringValue === '' ? null : initialStringValue}
                  disabled={frozen}
                  required={field.required}
                >
                  <SelectLabel>{labelContent}</SelectLabel>
                  <SelectTrigger className="min-w-0">
                    <SelectValue
                      className="block truncate"
                      placeholder={renderText(field.placeholder) || ''}
                    />
                  </SelectTrigger>
                  <SelectContent>
                    {!(field.options ?? []).includes('') && (
                      <SelectItem className="h-auto min-h-8 py-1.5" value="">
                        <SelectItemText className="wrap-anywhere whitespace-normal">
                          {emptyOptionLabel}
                        </SelectItemText>
                        <SelectItemIndicator />
                      </SelectItem>
                    )}
                    {(field.options ?? []).map((option) => (
                      <SelectItem key={option} className="h-auto min-h-8 py-1.5" value={option}>
                        <SelectItemText className="wrap-anywhere whitespace-normal">
                          {option || emptyOptionLabel}
                        </SelectItemText>
                        <SelectItemIndicator />
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <FieldError match="valueMissing" role="alert">
                  {validationMessage(field, 'required')}
                </FieldError>
                <FieldError match="customError" role="alert" />
                {field.hint && <FieldDescription>{renderText(field.hint)}</FieldDescription>}
              </Field>
            )
          }

          return (
            <Field
              key={field.key}
              className="grid-cols-1"
              name={field.key}
              disabled={frozen}
              validationMode="onChange"
              validate={(value) => validateField(field, value)}
            >
              <FieldLabel>{labelContent}</FieldLabel>
              {['textarea', 'paragraph', 'json', 'json_object'].includes(field.type) ? (
                <Textarea
                  name={field.key}
                  defaultValue={initialStringValue}
                  disabled={frozen}
                  required={field.required}
                  maxLength={field.max_length ?? undefined}
                  placeholder={renderText(field.placeholder) || undefined}
                  className="min-h-18 resize-y"
                />
              ) : (
                <Input
                  name={field.key}
                  type={field.type === 'number' || field.type === 'url' ? field.type : 'text'}
                  step={field.type === 'number' ? 'any' : undefined}
                  defaultValue={initialStringValue}
                  disabled={frozen}
                  required={field.required}
                  maxLength={field.max_length ?? undefined}
                  placeholder={renderText(field.placeholder) || undefined}
                />
              )}
              <FieldError match="valueMissing" role="alert">
                {validationMessage(field, 'required')}
              </FieldError>
              <FieldError match="badInput" role="alert">
                {validationMessage(field, 'invalid-number')}
              </FieldError>
              <FieldError match="typeMismatch" role="alert">
                {validationMessage(field, 'invalid-value')}
              </FieldError>
              <FieldError match="customError" role="alert" />
              {field.hint && <FieldDescription>{renderText(field.hint)}</FieldDescription>}
            </Field>
          )
        })}
      </Form>
    )
  },
)
