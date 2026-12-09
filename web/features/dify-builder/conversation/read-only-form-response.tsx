import type { ConversationItem, FormField } from '../types'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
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
import { FILE_FIELD_TYPES, toFileEntities } from '../form-files'
import { useBuilderText } from '../i18n/use-builder-text'

type ResponseField = NonNullable<
  Extract<ConversationItem, { kind: 'interaction_response' }>['payload']['fields']
>[number]

const MULTILINE_TYPES = new Set(['textarea', 'paragraph', 'json', 'json_object'])

export const ReadOnlyFormResponse = ({
  fields,
  sourceFields,
  replyLanguage,
}: {
  fields: ResponseField[]
  replyLanguage?: string
  sourceFields?: FormField[]
}) => {
  const { renderText } = useBuilderText(replyLanguage)
  const sourceFieldsByKey = new Map(sourceFields?.map((field) => [field.key, field]) ?? [])

  return (
    <div className="flex min-w-0 flex-col gap-3 px-2 pb-2 wrap-anywhere">
      {fields.map((field) => {
        const sourceField = sourceFieldsByKey.get(field.key)
        const type = sourceField?.type
        const isBoolean = type === 'bool' || type === 'checkbox' || typeof field.value === 'boolean'
        if (isBoolean) {
          return (
            <Field key={field.key} className="grid-cols-1" name={field.key}>
              <FieldLabel className="flex max-w-full items-center gap-2">
                <Checkbox checked={field.value === true} disabled />
                <span className="min-w-0">{renderText(field.label)}</span>
              </FieldLabel>
            </Field>
          )
        }

        if (type === 'select') {
          return (
            <Field key={field.key} className="grid-cols-1" name={field.key}>
              <Select<string>
                value={typeof field.value === 'string' && field.value ? field.value : null}
                readOnly
              >
                <SelectLabel>{renderText(field.label)}</SelectLabel>
                <SelectTrigger className="min-w-0">
                  <SelectValue className="block truncate">
                    {() => renderText(field.display_value)}
                  </SelectValue>
                </SelectTrigger>
                <SelectContent>
                  {(sourceField?.options ?? []).map((option) => (
                    <SelectItem key={option} className="h-auto min-h-8 py-1.5" value={option}>
                      <SelectItemText className="wrap-anywhere whitespace-normal">
                        {option}
                      </SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
          )
        }

        if (type && FILE_FIELD_TYPES.has(type)) {
          const files = toFileEntities(field.value)
          return (
            <Fieldset key={field.key}>
              <FieldsetLegend className="mb-1 max-w-full system-xs-medium text-text-secondary">
                {renderText(field.label)}
              </FieldsetLegend>
              <ul className="flex min-h-8 flex-col gap-1 rounded-lg bg-components-input-bg-normal px-3 py-1.75 system-sm-regular text-components-input-text-filled">
                {files.length > 0 ? (
                  files.map((file) => (
                    <li key={file.id} className="flex min-w-0 items-center gap-2">
                      <span aria-hidden className="i-ri-attachment-2 size-4 shrink-0" />
                      <span className="min-w-0 wrap-break-word">{file.name}</span>
                    </li>
                  ))
                ) : (
                  <li>{renderText(field.display_value)}</li>
                )}
              </ul>
            </Fieldset>
          )
        }

        const isMultiline =
          (type !== undefined && MULTILINE_TYPES.has(type)) ||
          (typeof field.value === 'string' && field.value.includes('\n')) ||
          (typeof field.value === 'object' && field.value !== null)
        const isNumber = type === 'number' && typeof field.value === 'number'
        const value = isNumber ? String(field.value) : renderText(field.display_value)

        return (
          <Field key={field.key} className="grid-cols-1" name={field.key}>
            <FieldLabel>{renderText(field.label)}</FieldLabel>
            {isMultiline ? (
              <Textarea
                value={value}
                readOnly
                className="min-h-18 resize-none"
                onValueChange={() => undefined}
              />
            ) : (
              <Input type={isNumber ? 'number' : 'text'} value={value} readOnly />
            )}
          </Field>
        )
      })}
    </div>
  )
}
