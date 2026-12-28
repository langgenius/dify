import type { DeclaredOutputConfig } from '@dify/contracts/api/console/apps/types.gen'
import type { HotkeyChord } from '@tanstack/react-hotkeys'
import type { Ref, RefObject } from 'react'
import type {
  AgentOutputVariablesProps,
  EditableOutputConfig,
  EditingState,
  OutputDraft,
} from './utils'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import { Switch } from '@langgenius/dify-ui/switch'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useFormatForDisplay, useHotkey } from '@tanstack/react-hotkeys'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { OutputTypeSelect } from './type-select'
import {
  createOutputFromDraft,
  getDefaultValueErrorKey,
  OUTPUT_NAME_PATTERN,
  OUTPUT_NAME_PATTERN_SOURCE,
} from './utils'

const CONFIRM_HOTKEY = 'Mod+Enter' satisfies HotkeyChord

function ConfirmHotkeyHint() {
  const formatForDisplay = useFormatForDisplay()
  const displayKeys = formatForDisplay(CONFIRM_HOTKEY, { parts: true })

  return (
    <KbdGroup aria-hidden="true">
      {displayKeys.map((key) => (
        <Kbd key={key} color="white">
          {key}
        </Kbd>
      ))}
    </KbdGroup>
  )
}

export type OutputEditFormProps = {
  'aria-label'?: string
  className?: string
  formRef?: RefObject<HTMLFormElement | null>
  nameInputRef?: Ref<HTMLInputElement>
  existingOutputs: EditableOutputConfig[]
  editingIndex?: number
  allowDefaultValue?: boolean
  isOutputDefaultValid?: AgentOutputVariablesProps['isOutputDefaultValid']
  parentOutput?: { name: string; onEdit: () => void }
  reservedNames?: ReadonlySet<string>
  state: EditingState
  onCancel: () => void
  onConfirm: (output: DeclaredOutputConfig, state: EditingState) => false | void
}

export function OutputEditForm({
  'aria-label': label,
  className,
  formRef,
  nameInputRef,
  existingOutputs,
  editingIndex,
  allowDefaultValue = true,
  isOutputDefaultValid,
  parentOutput,
  reservedNames,
  state,
  onCancel,
  onConfirm,
}: OutputEditFormProps) {
  const { t } = useTranslation(['common', 'workflowAgent'])
  const localFormRef = useRef<HTMLFormElement>(null)
  const editorRef = formRef ?? localFormRef
  const [draft, setDraft] = useState(state.draft)
  const [hasParentDefaultError, setHasParentDefaultError] = useState(false)
  const trimmedName = draft.name.trim()
  const duplicateName = existingOutputs.some(
    (output, index) => output.name === trimmedName && index !== editingIndex,
  )
  const nameInvalid = !!trimmedName && !OUTPUT_NAME_PATTERN.test(trimmedName)
  const reservedName = reservedNames?.has(trimmedName) ?? false
  const hasNameError = duplicateName || nameInvalid || reservedName
  const defaultValueErrorKey = allowDefaultValue
    ? getDefaultValueErrorKey(draft, isOutputDefaultValid)
    : null
  const confirmDisabled =
    !trimmedName || nameInvalid || duplicateName || reservedName || !!defaultValueErrorKey
  function updateDraft(next: Partial<OutputDraft>) {
    setDraft((prev) => ({ ...prev, ...next }))
    setHasParentDefaultError(false)
  }
  function handleConfirm() {
    if (confirmDisabled) return
    const output = createOutputFromDraft(draft, { includeDefaultValue: allowDefaultValue })
    if (onConfirm(output, state) === false) setHasParentDefaultError(true)
  }
  useHotkey(
    CONFIRM_HOTKEY,
    (event) => {
      if (event.defaultPrevented || event.isComposing) return
      event.preventDefault()
      event.stopPropagation()
      if (event.repeat) return
      editorRef.current?.requestSubmit()
    },
    {
      target: editorRef,
      enabled: !confirmDisabled,
      ignoreInputs: false,
      preventDefault: false,
      stopPropagation: false,
    },
  )
  return (
    <Form
      ref={editorRef}
      aria-label={label}
      className={cn('flex flex-col overflow-hidden rounded-xl', className)}
      onSubmit={(event) => {
        event.preventDefault()
        handleConfirm()
      }}
    >
      <div className="px-2 pt-2">
        <div className="grid grid-cols-[repeat(3,auto)] items-center justify-start gap-x-2 gap-y-1">
          <Field name="name" invalid={hasNameError} className="contents">
            <FieldLabel className="sr-only">
              {t(($) => $['nodes.agent.outputVars.nameLabel'], { ns: 'workflowAgent' })}
            </FieldLabel>
            <Input
              ref={nameInputRef}
              required
              pattern={OUTPUT_NAME_PATTERN_SOURCE}
              value={draft.name}
              placeholder={t(($) => $['nodes.agent.outputVars.namePlaceholder'], {
                ns: 'workflowAgent',
              })}
              // oxlint-disable-next-line shadcn/no-restyle -- The output variable name is an inline code-style editor in a compact row.
              className="h-6 w-24 rounded-md px-1.5 py-0 code-sm-semibold"
              onChange={(event) => updateDraft({ name: event.currentTarget.value })}
            />
            {hasNameError && (
              <FieldError match className="col-span-full row-start-2 px-1">
                {duplicateName
                  ? t(($) => $['nodes.agent.outputVars.nameDuplicate'], { ns: 'workflowAgent' })
                  : t(($) => $['nodes.agent.outputVars.nameInvalid'], { ns: 'workflowAgent' })}
              </FieldError>
            )}
          </Field>
          <OutputTypeSelect value={draft.type} onChange={(value) => updateDraft({ type: value })} />
          <Field name="required" className="contents">
            <FieldLabel className="flex h-6 cursor-pointer items-center gap-x-1 system-xs-regular text-text-tertiary">
              <Switch
                size="xs"
                checked={draft.required}
                onCheckedChange={(required) => updateDraft({ required })}
              />
              {t(($) => $['nodes.agent.outputVars.requiredLabel'], { ns: 'workflowAgent' })}
            </FieldLabel>
          </Field>
        </div>
        <Field name="description" className="contents">
          <FieldLabel className="sr-only">
            {t(($) => $['nodes.agent.outputVars.descriptionLabel'], { ns: 'workflowAgent' })}
          </FieldLabel>
          <Input
            value={draft.description}
            placeholder={t(($) => $['nodes.agent.outputVars.descriptionPlaceholder'], {
              ns: 'workflowAgent',
            })}
            // oxlint-disable-next-line shadcn/no-restyle -- The description is a borderless inline editor under the output variable row.
            className="mt-2 h-5 rounded-md border-transparent bg-transparent px-1 py-0 system-xs-regular shadow-none hover:border-transparent hover:bg-transparent focus:bg-transparent"
            onChange={(event) => updateDraft({ description: event.currentTarget.value })}
          />
        </Field>
      </div>
      {allowDefaultValue && (
        <Collapsible>
          <CollapsibleTrigger className="group/collapsible flex h-8 min-h-8 w-full touch-manipulation items-center justify-start gap-2 gap-x-0.5 border-y border-divider-subtle ps-2.5 pe-2 text-start system-xs-regular text-text-tertiary select-none hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:-outline-offset-2">
            <span
              aria-hidden="true"
              className="i-ri-arrow-down-double-line size-3 transition-transform duration-100 ease-out group-data-panel-open/collapsible:rotate-180 motion-reduce:transition-none"
            />
            {t(($) => $['nodes.agent.outputVars.showAdvancedOptions'], { ns: 'workflowAgent' })}
          </CollapsibleTrigger>
          <CollapsiblePanel className="border-t border-divider-subtle">
            <div className="px-3 py-2">
              <Field name="defaultValue" invalid={!!defaultValueErrorKey}>
                <FieldLabel className="system-xs-medium">
                  {t(($) => $['nodes.agent.outputVars.defaultValueLabel'], {
                    ns: 'workflowAgent',
                  })}
                </FieldLabel>
                <Textarea
                  size="sm"
                  value={draft.defaultValue}
                  placeholder={t(($) => $['nodes.agent.outputVars.defaultValuePlaceholder'], {
                    ns: 'workflowAgent',
                  })}
                  className="min-h-6"
                  onValueChange={(defaultValue) => updateDraft({ defaultValue })}
                />
                {defaultValueErrorKey && (
                  <FieldError match className="py-0 system-xs-regular text-text-destructive">
                    {t(($) => $[defaultValueErrorKey], { ns: 'workflowAgent' })}
                  </FieldError>
                )}
              </Field>
            </div>
          </CollapsiblePanel>
        </Collapsible>
      )}
      {hasParentDefaultError && (
        <div className="flex flex-wrap items-center justify-between gap-1 px-3 pt-2">
          <p role="alert" className="system-xs-regular text-text-destructive">
            {t(($) => $['nodes.agent.outputVars.defaultValueTypeMismatch'], {
              ns: 'workflowAgent',
            })}
          </p>
          {parentOutput && (
            <Button type="button" size="sm" variant="tertiary" onClick={parentOutput.onEdit}>
              {t(($) => $['nodes.agent.outputVars.edit'], {
                ns: 'workflowAgent',
                name: parentOutput.name,
              })}
            </Button>
          )}
        </div>
      )}
      <div className="flex h-12 items-center justify-end gap-x-2 px-3">
        <Button type="button" size="sm" variant="secondary" onClick={onCancel}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </Button>
        <Button type="submit" size="sm" variant="primary" disabled={confirmDisabled}>
          {t(($) => $['nodes.agent.outputVars.confirm'], { ns: 'workflowAgent' })}
          <ConfirmHotkeyHint />
        </Button>
      </div>
    </Form>
  )
}
