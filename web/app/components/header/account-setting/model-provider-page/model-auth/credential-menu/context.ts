import type { Credential, CustomModel, ModelProvider } from '../../declarations'
import { createContext, use } from 'react'

export type CredentialMenuTarget = {
  provider: ModelProvider
  /** The custom model the credential belongs to. Without one it is the provider's own. */
  model?: CustomModel
  credential: Credential
}

type CredentialMenuContextValue = {
  close: () => void
  /** Closes the menu and opens the form of `credential`, or an empty one. */
  openForm: (target: Omit<CredentialMenuTarget, 'credential'> & { credential?: Credential }) => void
  /** Closes the menu and asks before deleting `credential`. */
  confirmDelete: (target: CredentialMenuTarget) => void
}

export const CredentialMenuContext = createContext<CredentialMenuContextValue | null>(null)

export function useCredentialMenu() {
  const menu = use(CredentialMenuContext)
  if (!menu) throw new Error('Render the parts of a credential menu inside CredentialMenu.')
  return menu
}
