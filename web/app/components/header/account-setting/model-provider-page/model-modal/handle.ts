'use client'

import type { ComponentProps } from 'react'
import type { Credential } from '../declarations'
import type ModelModal from './index'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { CredentialForm } from './lazy-form'

export type CredentialSaved = (
  credential: Credential | undefined,
  values: Record<string, unknown>,
) => void

export const modelCredentialDialog = createDialogHandle<
  Omit<ComponentProps<typeof ModelModal>, 'onSuccess' | 'isPending' | 'onRunAction'> & {
    onSave?: CredentialSaved
  }
>()

export const preloadModelCredentialDialog = () => {
  CredentialForm.preload()
}
