import type { SubmitEvent } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import { Input } from '@langgenius/dify-ui/input'
import { NumberField, NumberFieldGroup, NumberFieldInput } from '@langgenius/dify-ui/number-field'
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
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useCallback, useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useChatContextSelector } from '@/app/components/base/chat/chat/context'
import {
  DatePicker,
  DatePickerClear,
  DatePickerContent,
  DatePickerGroup,
  DatePickerLabel,
  DatePickerTrigger,
} from '@/app/components/base/date-time-picker/date-picker'
import {
  DateTimePicker,
  DateTimePickerClear,
  DateTimePickerContent,
  DateTimePickerGroup,
  DateTimePickerLabel,
  DateTimePickerTrigger,
} from '@/app/components/base/date-time-picker/date-time-picker'
import { parseDateValue } from '@/app/components/base/date-time-picker/date-value'
import {
  TimePicker,
  TimePickerClear,
  TimePickerContent,
  TimePickerGroup,
  TimePickerLabel,
  TimePickerTrigger,
} from '@/app/components/base/date-time-picker/time-picker'
import { SecretInput } from '@/app/components/base/secret-input'
import { MARKDOWN_FORM_FIELD_NAME_EXTRA_CHARS, MARKDOWN_FORM_FIELD_NAME_MAX_LENGTH } from '@/config'
import { getBrowserTimezone } from '@/utils/browser-timezone'
import { getMarkdownButtonAppearance } from './button-appearance'
import { parseFormInstant, parseFormTime } from './date-values'

const DATA_FORMAT = {
  TEXT: 'text',
  JSON: 'json',
} as const

const SUPPORTED_TAGS = {
  LABEL: 'label',
  INPUT: 'input',
  TEXTAREA: 'textarea',
  BUTTON: 'button',
} as const

const SUPPORTED_TYPES = {
  TEXT: 'text',
  PASSWORD: 'password',
  EMAIL: 'email',
  NUMBER: 'number',
  DATE: 'date',
  TIME: 'time',
  DATETIME: 'datetime',
  CHECKBOX: 'checkbox',
  SELECT: 'select',
  HIDDEN: 'hidden',
} as const

type SupportedType = (typeof SUPPORTED_TYPES)[keyof typeof SUPPORTED_TYPES]

const SUPPORTED_TYPES_SET = new Set<string>(Object.values(SUPPORTED_TYPES))
const PICKER_TYPES = new Set<string>([
  SUPPORTED_TYPES.DATE,
  SUPPORTED_TYPES.TIME,
  SUPPORTED_TYPES.DATETIME,
])

const SAFE_NAME_RE = /^\p{L}[\p{L}\p{M}\p{N}_-]*$/u
// Treat operator-provided characters literally instead of interpolating them into a regular expression.
const EXTRA_SAFE_NAME_CHARS = new Set(MARKDOWN_FORM_FIELD_NAME_EXTRA_CHARS)
const PROTOTYPE_POISON_KEYS = new Set(['__proto__', 'constructor', 'prototype'])

function isSafeName(name: unknown): name is string {
  if (
    typeof name !== 'string' ||
    name.length === 0 ||
    name.length > MARKDOWN_FORM_FIELD_NAME_MAX_LENGTH
  )
    return false

  const [firstChar, ...remainingChars] = Array.from(name)
  return (
    firstChar !== undefined &&
    SAFE_NAME_RE.test(firstChar) &&
    remainingChars.every(
      (char) => SAFE_NAME_RE.test(`A${char}`) || EXTRA_SAFE_NAME_CHARS.has(char),
    ) &&
    !PROTOTYPE_POISON_KEYS.has(name)
  )
}

type HastText = {
  type: 'text'
  value: string
}

type HastElement = {
  type: 'element'
  tagName: string
  properties: Record<string, unknown>
  children: Array<HastElement | HastText>
}

type FormValue = string | number | boolean | Date | undefined
type FormValues = Record<string, FormValue>
type EditState = {
  source: HastElement[]
  edits: FormValues
}

function getTextContent(node: HastElement): string {
  const textChild = node.children.find((c): c is HastText => c.type === 'text')
  return textChild?.value ?? ''
}

function isPrimitive(val: unknown): val is string | number | boolean {
  return typeof val === 'string' || typeof val === 'number' || typeof val === 'boolean'
}

function getLabelTarget(node: HastElement): string {
  return str(node.properties.htmlFor) || str(node.properties.for) || str(node.properties.name)
}

function str(val: unknown): string {
  if (isPrimitive(val)) return String(val)
  if (Array.isArray(val)) {
    // HAST parses space-separated attributes like `htmlFor` as token arrays.
    const tokens: string[] = []
    for (const item of val) {
      if (isPrimitive(item)) {
        const token = String(item)
        if (token) tokens.push(token)
      }
    }
    return tokens.join(' ')
  }
  return ''
}

function computeInitialFormValues(children: HastElement[]): FormValues {
  const init: FormValues = Object.create(null) as FormValues
  for (const child of children) {
    if (child.tagName !== SUPPORTED_TAGS.INPUT && child.tagName !== SUPPORTED_TAGS.TEXTAREA)
      continue
    const name = child.properties.name
    if (!isSafeName(name)) continue

    const type = child.tagName === SUPPORTED_TAGS.INPUT ? str(child.properties.type) : ''

    if (type === SUPPORTED_TYPES.HIDDEN) {
      init[name] = str(child.properties.value)
    } else if (
      type === SUPPORTED_TYPES.DATE ||
      type === SUPPORTED_TYPES.DATETIME ||
      type === SUPPORTED_TYPES.TIME
    ) {
      const raw = child.properties.value
      init[name] =
        type === SUPPORTED_TYPES.DATE
          ? parseDateValue(raw)
          : type === SUPPORTED_TYPES.TIME
            ? parseFormTime(raw)
            : parseFormInstant(raw)
    } else if (type === SUPPORTED_TYPES.CHECKBOX) {
      const { checked, value } = child.properties
      const hasInitialValue = checked != null || value != null
      init[name] = hasInitialValue ? !!checked || value === true || value === 'true' : undefined
    } else {
      init[name] = child.properties.value != null ? str(child.properties.value) : undefined
    }
  }
  return init
}

function getElementKey(child: HastElement, index: number): string {
  const tag = child.tagName
  const name = str(child.properties.name)
  const type = str(child.properties.type)

  if (tag === SUPPORTED_TAGS.LABEL) return `label-${index}-${getLabelTarget(child)}`
  if (tag === SUPPORTED_TAGS.INPUT) return `input-${index}-${type}-${name}`
  if (tag === SUPPORTED_TAGS.TEXTAREA) return `textarea-${index}-${name}`
  if (tag === SUPPORTED_TAGS.BUTTON) return `button-${index}-${getTextContent(child)}`
  return `${tag}-${index}`
}

const MarkdownForm = ({ node }: { node: HastElement }) => {
  const formId = useId()
  const { t } = useTranslation(['common'])
  const timeZone = getBrowserTimezone() ?? 'UTC'
  const typedNode = node
  const onSend = useChatContextSelector((value) => value.onSend)
  const [isSubmitting, setIsSubmitting] = useState(false)

  const elementChildren = useMemo(
    () => typedNode.children.filter((c): c is HastElement => c.type === 'element'),
    [typedNode.children],
  )

  const baseFormValues = useMemo(() => computeInitialFormValues(elementChildren), [elementChildren])

  const [editState, setEditState] = useState<EditState>(() => ({
    source: elementChildren,
    edits: {},
  }))

  const formValues = useMemo<FormValues>(() => {
    if (editState.source === elementChildren) return { ...baseFormValues, ...editState.edits }
    return baseFormValues
  }, [editState, baseFormValues, elementChildren])

  const updateValue = useCallback(
    (name: string, value: FormValue) => {
      if (!isSafeName(name)) return
      setEditState((prev) => ({
        source: elementChildren,
        edits: {
          ...(prev.source === elementChildren ? prev.edits : {}),
          [name]: value,
        },
      }))
    },
    [elementChildren],
  )

  const getFormOutput = useCallback((): Record<string, string | boolean | undefined> => {
    const out = Object.create(null) as Record<string, string | boolean | undefined>
    for (const child of elementChildren) {
      if (child.tagName !== SUPPORTED_TAGS.INPUT && child.tagName !== SUPPORTED_TAGS.TEXTAREA)
        continue
      const name = child.properties.name
      if (!isSafeName(name) || child.properties.disabled) continue
      let value: FormValue = formValues[name]
      if (value instanceof Date) value = value.toISOString()
      if (value === undefined) continue
      if (typeof value === 'boolean') out[name] = value
      else out[name] = String(value)
    }
    return out
  }, [elementChildren, formValues])

  const onSubmit = useCallback(
    async (e: SubmitEvent<HTMLFormElement>) => {
      e.preventDefault()
      e.stopPropagation()
      if (isSubmitting) return
      setIsSubmitting(true)
      try {
        const format = str(typedNode.properties.dataFormat) || DATA_FORMAT.TEXT
        const result = getFormOutput()
        if (format === DATA_FORMAT.JSON) {
          await onSend?.(JSON.stringify(result))
        } else {
          const textResult = Object.entries(result)
            .map(([key, value]) => `${key}: ${value}`)
            .join('\n')
          await onSend?.(textResult)
        }
      } catch {
        setIsSubmitting(false)
      }
    },
    [isSubmitting, typedNode.properties.dataFormat, getFormOutput, onSend],
  )

  return (
    <form autoComplete="off" className="flex flex-col self-stretch" onSubmit={onSubmit}>
      {elementChildren.map((child, index) => {
        const key = getElementKey(child, index)
        if (child.tagName === SUPPORTED_TAGS.LABEL) {
          const target = elementChildren.find(
            (node) =>
              node.tagName === SUPPORTED_TAGS.INPUT &&
              isSafeName(str(node.properties.name)) &&
              getLabelTarget(child) === (str(node.properties.id) || str(node.properties.name)),
          )
          if (target && PICKER_TYPES.has(str(target.properties.type))) return null
          return (
            <label
              key={key}
              htmlFor={`${formId}-${getLabelTarget(child)}`}
              className={cn(
                'my-2 system-md-semibold text-text-secondary',
                target &&
                  str(target.properties.type) === SUPPORTED_TYPES.CHECKBOX &&
                  'cursor-pointer',
              )}
            >
              {getTextContent(child)}
            </label>
          )
        }

        if (
          child.tagName === SUPPORTED_TAGS.INPUT &&
          SUPPORTED_TYPES_SET.has(str(child.properties.type))
        ) {
          const name = str(child.properties.name)
          if (!isSafeName(name)) return null

          const type = str(child.properties.type) as SupportedType
          const controlId = `${formId}-${str(child.properties.id) || name}`
          const fieldLabel = elementChildren.find(
            (node) =>
              node.tagName === SUPPORTED_TAGS.LABEL &&
              getLabelTarget(node) === (str(child.properties.id) || name),
          )
          const hasExternalLabel = Boolean(fieldLabel)
          const pickerLabel = fieldLabel ? getTextContent(fieldLabel) : name
          const pickerProps = {
            name,
            required: Boolean(child.properties.required),
            disabled: Boolean(child.properties.disabled),
            readOnly: Boolean(child.properties.readOnly),
            placeholder: str(child.properties.placeholder) || undefined,
          }
          const clearLabel = t(($) => $['operation.clear'])
          if (type === SUPPORTED_TYPES.DATE) {
            return (
              <DatePicker
                key={key}
                {...pickerProps}
                value={(formValues[name] as string | undefined) ?? null}
                onValueChange={(date) => updateValue(name, date ?? undefined)}
              >
                <DatePickerLabel
                  className={fieldLabel ? 'my-2 system-md-semibold text-text-secondary' : 'sr-only'}
                >
                  {pickerLabel}
                </DatePickerLabel>
                <DatePickerGroup>
                  <DatePickerTrigger id={controlId} />
                  <DatePickerClear aria-label={clearLabel} />
                </DatePickerGroup>
                <DatePickerContent />
              </DatePicker>
            )
          }
          if (type === SUPPORTED_TYPES.DATETIME) {
            return (
              <DateTimePicker
                key={key}
                {...pickerProps}
                timeZone={timeZone}
                value={(formValues[name] as Date | undefined) ?? null}
                onValueChange={(date) => updateValue(name, date ?? undefined)}
              >
                <DateTimePickerLabel
                  className={fieldLabel ? 'my-2 system-md-semibold text-text-secondary' : 'sr-only'}
                >
                  {pickerLabel}
                </DateTimePickerLabel>
                <DateTimePickerGroup>
                  <DateTimePickerTrigger id={controlId} />
                  <DateTimePickerClear aria-label={clearLabel} />
                </DateTimePickerGroup>
                <DateTimePickerContent />
              </DateTimePicker>
            )
          }
          if (type === SUPPORTED_TYPES.TIME) {
            return (
              <TimePicker
                key={key}
                {...pickerProps}
                value={(formValues[name] as string | undefined) ?? null}
                onValueChange={(time) => updateValue(name, time ?? undefined)}
              >
                <TimePickerLabel
                  className={fieldLabel ? 'my-2 system-md-semibold text-text-secondary' : 'sr-only'}
                >
                  {pickerLabel}
                </TimePickerLabel>
                <TimePickerGroup>
                  <TimePickerTrigger id={controlId} />
                  <TimePickerClear aria-label={clearLabel} />
                </TimePickerGroup>
                <TimePickerContent />
              </TimePicker>
            )
          }
          if (type === SUPPORTED_TYPES.CHECKBOX) {
            const label = str(child.properties.dataTip || child.properties['data-tip'])
            const checkboxAriaLabel = label || (hasExternalLabel ? undefined : name)
            return (
              <div className="mt-2 flex h-6 items-center space-x-2" key={key}>
                <Checkbox
                  id={controlId}
                  disabled={Boolean(child.properties.disabled)}
                  checked={!!formValues[name]}
                  aria-label={checkboxAriaLabel}
                  onCheckedChange={(checked) => updateValue(name, checked)}
                />
                {label && <span>{label}</span>}
              </div>
            )
          }
          if (type === SUPPORTED_TYPES.SELECT) {
            const rawOptions =
              child.properties.dataOptions || child.properties['data-options'] || []
            let options: string[] = []
            if (typeof rawOptions === 'string') {
              try {
                const parsed: unknown = JSON.parse(rawOptions)
                if (Array.isArray(parsed))
                  options = parsed.filter((o): o is string => typeof o === 'string')
              } catch (error) {
                console.error('Failed to parse data-options JSON:', rawOptions, error)
                options = []
              }
            } else if (Array.isArray(rawOptions)) {
              options = rawOptions.filter((o): o is string => typeof o === 'string')
            }
            return (
              <Select
                key={key}
                disabled={Boolean(child.properties.disabled)}
                value={(formValues[name] as string | undefined) ?? null}
                onValueChange={(val) => {
                  if (val != null) updateValue(name, val)
                }}
              >
                <SelectTrigger id={controlId} aria-label={hasExternalLabel ? undefined : name}>
                  <SelectValue />
                  <SelectIcon />
                </SelectTrigger>
                <SelectContent>
                  {options.map((option) => (
                    <SelectItem key={option} value={option}>
                      <SelectItemText>{option}</SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )
          }

          if (type === SUPPORTED_TYPES.HIDDEN) {
            return (
              <input
                key={key}
                type="hidden"
                disabled={Boolean(child.properties.disabled)}
                name={name}
                value={str(formValues[name] ?? child.properties.value)}
              />
            )
          }

          if (type === SUPPORTED_TYPES.NUMBER) {
            const value = formValues[name]
            return (
              <NumberField
                key={key}
                disabled={Boolean(child.properties.disabled)}
                name={name}
                step="any"
                value={value == null || value === '' ? null : Number(value)}
                onValueChange={(value) => updateValue(name, value ?? '')}
              >
                <NumberFieldGroup>
                  <NumberFieldInput
                    id={controlId}
                    aria-label={hasExternalLabel ? undefined : name}
                    placeholder={str(child.properties.placeholder)}
                  />
                </NumberFieldGroup>
              </NumberField>
            )
          }

          const inputProps = {
            disabled: Boolean(child.properties.disabled),
            id: controlId,
            'aria-label': hasExternalLabel ? undefined : name,
            name,
            placeholder: str(child.properties.placeholder),
            value: str(formValues[name]),
            onValueChange: (value: string) => updateValue(name, value),
          }
          if (type === SUPPORTED_TYPES.PASSWORD) return <SecretInput key={key} {...inputProps} />

          return <Input key={key} {...inputProps} type={type} />
        }

        if (child.tagName === SUPPORTED_TAGS.TEXTAREA) {
          const name = str(child.properties.name)
          if (!isSafeName(name)) return null
          const controlId = `${formId}-${str(child.properties.id) || name}`
          const hasExternalLabel = elementChildren.some(
            (node) =>
              node.tagName === SUPPORTED_TAGS.LABEL &&
              getLabelTarget(node) === (str(child.properties.id) || name),
          )
          return (
            <Textarea
              disabled={Boolean(child.properties.disabled)}
              id={controlId}
              aria-label={hasExternalLabel ? undefined : name}
              key={key}
              name={name}
              placeholder={str(child.properties.placeholder)}
              value={str(formValues[name])}
              onValueChange={(value) => updateValue(name, value)}
            />
          )
        }

        if (child.tagName === SUPPORTED_TAGS.BUTTON) {
          const appearance = getMarkdownButtonAppearance(
            child.properties.dataVariant,
            child.properties.dataSize,
          )

          return (
            <Button
              key={key}
              {...appearance}
              className="mt-4"
              disabled={isSubmitting}
              type="submit"
            >
              <span className="text-[13px]">{getTextContent(child)}</span>
            </Button>
          )
        }

        return (
          <p key={key}>
            Unsupported tag:
            {child.tagName}
          </p>
        )
      })}
    </form>
  )
}
MarkdownForm.displayName = 'MarkdownForm'
export default MarkdownForm
