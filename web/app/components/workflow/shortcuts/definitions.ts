import type { HotkeyChord, IndividualKey } from '@tanstack/react-hotkeys'

type WorkflowShortcutSurface = 'canvas' | 'menu'

type WorkflowCanvasShortcutDefinitionBase = {
  name: string
  description: string
}

type WorkflowCanvasHotkeyDefinition = WorkflowCanvasShortcutDefinitionBase & {
  hotkeys: readonly [HotkeyChord, ...HotkeyChord[]]
  displayHotkey?: HotkeyChord
  surfaces: readonly [WorkflowShortcutSurface, ...WorkflowShortcutSurface[]]
  allowRepeat?: boolean
}

type WorkflowCanvasHoldKeyDefinition = WorkflowCanvasShortcutDefinitionBase & {
  holdKey: IndividualKey
  surfaces: readonly ['canvas']
}

type WorkflowCanvasShortcutDefinition =
  | WorkflowCanvasHotkeyDefinition
  | WorkflowCanvasHoldKeyDefinition

export const WORKFLOW_CANVAS_SHORTCUTS = {
  'workflow.save-draft': {
    hotkeys: ['Mod+S'],
    surfaces: ['canvas'],
    name: 'Save draft',
    description: 'Save the current workflow draft',
  },
  'workflow.delete': {
    hotkeys: ['Delete', 'Backspace'],
    displayHotkey: 'Delete',
    surfaces: ['canvas', 'menu'],
    name: 'Delete selection',
    description: 'Delete selected workflow nodes or edges',
  },
  'workflow.copy': {
    hotkeys: ['Mod+C'],
    surfaces: ['canvas', 'menu'],
    name: 'Copy',
    description: 'Copy selected workflow nodes',
  },
  'workflow.paste': {
    hotkeys: ['Mod+V'],
    surfaces: ['canvas', 'menu'],
    name: 'Paste',
    description: 'Paste copied workflow nodes',
  },
  'workflow.duplicate': {
    hotkeys: ['Mod+D'],
    surfaces: ['canvas', 'menu'],
    name: 'Duplicate',
    description: 'Duplicate selected workflow nodes',
  },
  'workflow.undo': {
    hotkeys: ['Mod+Z'],
    surfaces: ['canvas'],
    name: 'Undo',
    description: 'Undo the previous workflow change',
  },
  'workflow.redo': {
    hotkeys: ['Mod+Y', 'Mod+Shift+Z'],
    displayHotkey: 'Mod+Y',
    surfaces: ['canvas'],
    name: 'Redo',
    description: 'Redo the next workflow change',
  },
  'workflow.pointer-mode': {
    hotkeys: ['V'],
    surfaces: ['canvas'],
    name: 'Pointer mode',
    description: 'Switch to pointer mode',
  },
  'workflow.hand-mode': {
    hotkeys: ['H'],
    surfaces: ['canvas'],
    name: 'Hand mode',
    description: 'Switch to hand mode',
  },
  'workflow.comment-mode': {
    hotkeys: ['C'],
    surfaces: ['canvas'],
    name: 'Comment mode',
    description: 'Switch to comment mode',
  },
  'workflow.organize': {
    hotkeys: ['Mod+O'],
    surfaces: ['canvas'],
    name: 'Organize blocks',
    description: 'Automatically organize workflow blocks',
  },
  'workflow.zoom-to-fit': {
    hotkeys: ['Mod+1'],
    surfaces: ['canvas', 'menu'],
    name: 'Zoom to fit',
    description: 'Fit the workflow canvas into view',
  },
  'workflow.zoom-to-100': {
    hotkeys: ['Shift+1'],
    surfaces: ['canvas', 'menu'],
    name: 'Zoom to 100%',
    description: 'Zoom the workflow canvas to 100%',
  },
  'workflow.zoom-to-50': {
    hotkeys: ['Shift+5'],
    surfaces: ['canvas', 'menu'],
    name: 'Zoom to 50%',
    description: 'Zoom the workflow canvas to 50%',
  },
  'workflow.zoom-out': {
    hotkeys: ['Mod+-'],
    surfaces: ['canvas'],
    allowRepeat: true,
    name: 'Zoom out',
    description: 'Zoom out of the workflow canvas',
  },
  'workflow.zoom-in': {
    hotkeys: ['Mod+='],
    displayHotkey: 'Mod+=',
    surfaces: ['canvas'],
    allowRepeat: true,
    name: 'Zoom in',
    description: 'Zoom into the workflow canvas',
  },
  'workflow.download-import-log': {
    hotkeys: ['Mod+Shift+L'],
    surfaces: ['canvas'],
    name: 'Download import log',
    description: 'Download the workflow graph import log',
  },
  'workflow.dim-other-nodes': {
    holdKey: 'Shift',
    surfaces: ['canvas'],
    name: 'Dim other nodes',
    description: 'Dim nodes outside the current workflow selection',
  },
} as const satisfies Record<string, WorkflowCanvasShortcutDefinition>

export type WorkflowCanvasShortcutId = keyof typeof WORKFLOW_CANVAS_SHORTCUTS

export type WorkflowHotkeyId = {
  [
    Id in WorkflowCanvasShortcutId
  ]: (typeof WORKFLOW_CANVAS_SHORTCUTS)[Id] extends WorkflowCanvasHotkeyDefinition ? Id : never
}[WorkflowCanvasShortcutId]

type WorkflowHotkeyIdsForSurface<Surface extends WorkflowShortcutSurface> = {
  [
    Id in WorkflowHotkeyId
  ]: Surface extends (typeof WORKFLOW_CANVAS_SHORTCUTS)[Id]['surfaces'][number] ? Id : never
}[WorkflowHotkeyId]

export type WorkflowCanvasHotkeyId = WorkflowHotkeyIdsForSurface<'canvas'>
export type WorkflowMenuHotkeyId = WorkflowHotkeyIdsForSurface<'menu'>

export const getWorkflowCanvasShortcutDisplayKey = (
  id: WorkflowCanvasShortcutId,
): HotkeyChord | IndividualKey => {
  const shortcut = WORKFLOW_CANVAS_SHORTCUTS[id]

  if ('displayHotkey' in shortcut && shortcut.displayHotkey) return shortcut.displayHotkey
  if ('hotkeys' in shortcut) return shortcut.hotkeys[0]

  return shortcut.holdKey
}
