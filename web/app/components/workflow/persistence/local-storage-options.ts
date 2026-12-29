import { isBoolean, isNumber } from 'es-toolkit/predicate'
import { createLocalStorageItem, isOneOf } from '@/utils/storage'
import { NOTE_SHOW_AUTHOR_STORAGE_KEY } from '../note-node/constants'
import { ControlMode } from '../types'

export const nodePanelWidthStorage = createLocalStorageItem('workflow-node-panel-width', {
  is: isNumber,
})

export const previewPanelWidthStorage = createLocalStorageItem('debug-and-preview-panel-width', {
  is: isNumber,
})

export const variableInspectPanelHeightStorage = createLocalStorageItem(
  'workflow-variable-inpsect-panel-height',
  { is: isNumber },
)

export const controlModeStorage = createLocalStorageItem('workflow-operation-mode', {
  is: isOneOf(ControlMode.Pointer, ControlMode.Hand, ControlMode.Comment),
  format: 'text',
})

export const noteShowAuthorStorage = createLocalStorageItem(NOTE_SHOW_AUTHOR_STORAGE_KEY, {
  is: isBoolean,
  defaultValue: true,
})
