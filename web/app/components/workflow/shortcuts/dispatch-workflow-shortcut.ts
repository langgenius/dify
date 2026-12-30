import type { HotkeyPlatform } from '@tanstack/react-hotkeys'
import type { KeyboardEvent } from 'react'
import type { WorkflowHotkeyId } from './definitions'
import { matchesKeyboardEvent, useDefaultHotkeysOptions } from '@tanstack/react-hotkeys'
import { WORKFLOW_CANVAS_SHORTCUTS } from './definitions'

const TYPING_TARGET_SELECTOR =
  'input, textarea, select, [role="combobox"], [role="textbox"], [role="searchbox"]'

export function isWorkflowTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false
  if (target instanceof HTMLElement && target.isContentEditable) return true
  if (target.closest(TYPING_TARGET_SELECTOR)) return true

  const editableAncestor = target.closest('[contenteditable]')
  const editableValue = editableAncestor?.getAttribute('contenteditable')?.toLowerCase()
  return editableValue === '' || editableValue === 'true' || editableValue === 'plaintext-only'
}

type WorkflowShortcutHandler =
  | (() => void)
  | {
      handler: () => void
      enabled?: boolean
      shouldHandle?: () => boolean
      allowRepeat?: boolean
    }

export type WorkflowShortcutHandlers<Id extends WorkflowHotkeyId = WorkflowHotkeyId> = Record<
  Id,
  WorkflowShortcutHandler
>

export type PartialWorkflowShortcutHandlers<Id extends WorkflowHotkeyId = WorkflowHotkeyId> =
  Partial<Record<Id, WorkflowShortcutHandler | undefined>>

type DispatchWorkflowShortcutOptions = {
  container: HTMLElement | null
  platform?: HotkeyPlatform
}

export function dispatchWorkflowShortcut<Id extends WorkflowHotkeyId>(
  event: KeyboardEvent<HTMLElement>,
  handlers: PartialWorkflowShortcutHandlers<Id>,
  { container, platform }: DispatchWorkflowShortcutOptions,
): boolean {
  if (
    event.defaultPrevented ||
    event.nativeEvent.isComposing ||
    !(event.target instanceof Element) ||
    !container?.contains(event.target) ||
    isWorkflowTypingTarget(event.target)
  )
    return false

  for (const [id, entry] of Object.entries(handlers) as Array<
    [Id, WorkflowShortcutHandler | undefined]
  >) {
    if (!entry) continue

    const definition = WORKFLOW_CANVAS_SHORTCUTS[id]
    const handler = typeof entry === 'function' ? entry : entry.handler
    const enabled = typeof entry === 'function' ? true : (entry.enabled ?? true)
    const shouldHandle = typeof entry === 'function' ? undefined : entry.shouldHandle
    const defaultAllowRepeat = 'allowRepeat' in definition ? Boolean(definition.allowRepeat) : false
    const allowRepeat =
      typeof entry === 'function' ? defaultAllowRepeat : (entry.allowRepeat ?? defaultAllowRepeat)

    if (!enabled) continue

    const matched = definition.hotkeys.some((hotkey) =>
      matchesKeyboardEvent(event.nativeEvent, hotkey, platform),
    )
    if (!matched) continue

    if (shouldHandle && !shouldHandle()) continue

    event.preventDefault()
    event.stopPropagation()
    if (!event.repeat || allowRepeat) handler()
    return true
  }

  return false
}

export function useWorkflowShortcutPlatform(): HotkeyPlatform | undefined {
  const defaultOptions = useDefaultHotkeysOptions()
  return defaultOptions.hotkey?.platform ?? defaultOptions.platform
}
