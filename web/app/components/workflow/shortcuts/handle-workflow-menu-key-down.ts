import type { KeyboardEvent } from 'react'
import type { WorkflowMenuHotkeyId } from './definitions'
import type { PartialWorkflowShortcutHandlers } from './dispatch-workflow-shortcut'
import { dispatchWorkflowShortcut, useWorkflowShortcutPlatform } from './dispatch-workflow-shortcut'

export function useWorkflowMenuKeyDown() {
  const platform = useWorkflowShortcutPlatform()

  return (
    event: KeyboardEvent<HTMLElement>,
    handlers: PartialWorkflowShortcutHandlers<WorkflowMenuHotkeyId>,
  ) =>
    dispatchWorkflowShortcut(event, handlers, {
      container: event.currentTarget,
      platform,
    })
}
