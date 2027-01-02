import { isBoolean, isNumber } from 'es-toolkit/predicate'
import { createLocalStorageItem, isOneOf } from '@/utils/storage'
import { NOTE_SHOW_AUTHOR_STORAGE_KEY } from '../note-node/constants'
import { ControlMode } from '../types'

export const nodePanelWidthStorage = createLocalStorageItem('workflow-node-panel-width', {
  is: isNumber,
  defaultValue: 400,
})

export const previewPanelWidthStorage = createLocalStorageItem('debug-and-preview-panel-width', {
  is: isNumber,
  defaultValue: 400,
})

export const variableInspectPanelHeightStorage = createLocalStorageItem(
  'workflow-variable-inpsect-panel-height',
  { is: isNumber, defaultValue: 320 },
)

/** The mode the user works in. Comment mode is not one: it lasts until the user leaves it. */
export const controlModeStorage = createLocalStorageItem('workflow-operation-mode', {
  is: isOneOf(ControlMode.Pointer, ControlMode.Hand),
  format: 'text',
  defaultValue: ControlMode.Pointer,
})

export const noteShowAuthorStorage = createLocalStorageItem(NOTE_SHOW_AUTHOR_STORAGE_KEY, {
  is: isBoolean,
  defaultValue: true,
})
