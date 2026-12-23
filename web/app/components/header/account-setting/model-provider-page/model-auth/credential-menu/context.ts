import type { Credential, CustomModel, ModelProvider } from '../../declarations'
import { createContext, use } from 'react'

type CredentialMenuContextValue = {
  provider: ModelProvider
  close: () => void
  /** Closes the menu and opens the form of `credential`, or an empty one. */
  openForm: (target: { credential?: Credential; model?: CustomModel }) => void
  /** Closes the menu and asks before deleting `credential`. */
  confirmDelete: (target: { credential: Credential; model?: CustomModel }) => void
}

export const CredentialMenuContext = createContext<CredentialMenuContextValue | null>(null)

export function useCredentialMenu() {
  const menu = use(CredentialMenuContext)
  if (!menu) throw new Error('Render the parts of a credential menu inside CredentialMenu.')
  return menu
}
