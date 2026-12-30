import type { StoreApi } from 'zustand'
import type { Shape } from '../../store/workflow'
import { controlModeStorage } from '../../persistence/local-storage-options'
import { ControlMode } from '../../types'

export const currentMode = (store: Pick<StoreApi<Shape>, 'getState'>) =>
  store.getState().isCommentMode ? ControlMode.Comment : controlModeStorage.get()
