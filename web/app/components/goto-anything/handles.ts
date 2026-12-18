'use client'

import { createDialogHandle } from '@langgenius/dify-ui/dialog'
// oxlint-disable-next-line no-restricted-imports -- Shared handle for the swipe-down mobile GotoAnything bottom sheet.
import { createDrawerHandle } from '@langgenius/dify-ui/drawer'

export const gotoAnythingDialogHandle = createDialogHandle()

export const gotoAnythingDrawerHandle = createDrawerHandle()
