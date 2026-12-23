import { createContext } from 'react'

export const CredentialSessionPendingContext = createContext<((pending: boolean) => void) | null>(
  null,
)
