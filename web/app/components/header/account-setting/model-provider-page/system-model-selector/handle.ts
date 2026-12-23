'use client'

import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { SystemModelSession } from './lazy-session'

export const systemModelDialog = createDialogHandle()

export const preloadSystemModelDialog = () => {
  SystemModelSession.preload()
}
