import type { HotkeyChord } from '@tanstack/react-hotkeys'
import type { OutputEditFormProps } from './edit-form'
import { useHotkey } from '@tanstack/react-hotkeys'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { OutputEditForm } from './edit-form'

const CANCEL_HOTKEY = 'Escape' satisfies HotkeyChord

function focusNameInput(input: HTMLInputElement | null) {
  input?.focus()
}

export function OutputEditCard(
  props: Omit<OutputEditFormProps, 'aria-label' | 'className' | 'formRef' | 'nameInputRef'>,
) {
  const { t } = useTranslation(['workflowAgent'])
  const formRef = useRef<HTMLFormElement>(null)
  useHotkey(
    CANCEL_HOTKEY,
    (event) => {
      if (event.defaultPrevented || event.isComposing) return
      event.preventDefault()
      event.stopPropagation()
      if (event.repeat) return
      props.onCancel()
    },
    {
      target: formRef,
      ignoreInputs: false,
      preventDefault: false,
      stopPropagation: false,
    },
  )

  return (
    <OutputEditForm
      {...props}
      formRef={formRef}
      nameInputRef={focusNameInput}
      aria-label={t(($) => $['nodes.agent.outputVars.editorLabel'])}
      className="border border-components-panel-border bg-components-panel-bg shadow-md shadow-shadow-shadow-4"
    />
  )
}
