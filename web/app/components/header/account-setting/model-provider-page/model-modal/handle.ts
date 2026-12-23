'use client'

import type { ParserCredentialCreate } from '@dify/contracts/api/console/workspaces/types.gen'
import type { Credential, CustomModel, ModelProvider } from '../declarations'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { CredentialForm } from './lazy-form'

/** Runs after a save. `credential` is the edited one, or undefined for a new one. */
export type CredentialSaved = (
  credential: Credential | undefined,
  saved: ParserCredentialCreate,
) => void

/** Adds or edits an API key of the provider itself. */
export type ProviderCredentialPayload = {
  type: 'provider-credential'
  provider: ModelProvider
  credential?: Credential
  /** Opened from one model's settings, where the dialog calls it that model's credential. */
  inModelSettings?: boolean
  onSave?: CredentialSaved
}

/** Adds or edits a credential of one custom model. */
export type ModelCredentialPayload = {
  type: 'model-credential'
  provider: ModelProvider
  model: CustomModel
  credential?: Credential
  onSave?: CredentialSaved
}

/** Adds a custom model that the form asks for, together with its credential. */
export type NewModelPayload = {
  type: 'new-model'
  provider: ModelProvider
}

/** Adds a model the workspace already has credentials for, with one of them or a new one. */
export type KnownModelPayload = {
  type: 'known-model'
  provider: ModelProvider
  model: CustomModel
}

export type CredentialDialogPayload =
  | ProviderCredentialPayload
  | ModelCredentialPayload
  | NewModelPayload
  | KnownModelPayload

export const modelCredentialDialog = createDialogHandle<CredentialDialogPayload>()

export const preloadModelCredentialDialog = () => CredentialForm.preload()

type ModelSettingsCredential = {
  provider: ModelProvider
  /** The custom model the credential belongs to. Without one it is the provider's own. */
  model?: CustomModel
  credential?: Credential
  onSave?: CredentialSaved
}

/** Opens the form for a credential listed in a model's settings. */
export const openModelSettingsCredential = ({ model, ...target }: ModelSettingsCredential) =>
  modelCredentialDialog.openWithPayload(
    model
      ? { type: 'model-credential', model, ...target }
      : { type: 'provider-credential', inModelSettings: true, ...target },
  )
