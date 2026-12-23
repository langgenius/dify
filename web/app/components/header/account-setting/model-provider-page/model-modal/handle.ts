'use client'

import type { ParserCredentialCreate } from '@dify/contracts/api/console/workspaces/types.gen'
import type {
  ConfigurationMethodEnum,
  Credential,
  CustomConfigurationModelFixedFields,
  CustomModel,
  ModelModalModeEnum,
  ModelProvider,
} from '../declarations'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { CredentialForm } from './lazy-form'

/** Runs after a save. `credential` is the edited one, or undefined for a new one. */
export type CredentialSaved = (
  credential: Credential | undefined,
  saved: ParserCredentialCreate,
) => void

export type CredentialDialogPayload = {
  provider: ModelProvider
  configurateMethod: ConfigurationMethodEnum
  currentCustomConfigurationModelFixedFields?: CustomConfigurationModelFixedFields
  isModelCredential?: boolean
  mode?: ModelModalModeEnum
  model?: CustomModel
  credential?: Credential
  onSave?: CredentialSaved
}

export const modelCredentialDialog = createDialogHandle<CredentialDialogPayload>()

export const preloadModelCredentialDialog = () => CredentialForm.preload()
