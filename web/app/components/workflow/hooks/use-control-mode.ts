import { useStorageValue } from '@/utils/storage'
import { controlModeStorage } from '../persistence/local-storage-options'
import { useStore } from '../store/workflow'
import { ControlMode } from '../types'

/** The mode the canvas is in now, which can differ from the one the user prefers. */
export const useControlMode = () => {
  const preferredMode = useStorageValue(controlModeStorage)
  const isViewingHistory = useStore((s) => !!s.historyWorkflowData)
  const isCommentMode = useStore((s) => s.isCommentMode)

  if (isViewingHistory) return ControlMode.Hand
  if (isCommentMode) return ControlMode.Comment
  return preferredMode
}
