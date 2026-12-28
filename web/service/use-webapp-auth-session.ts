import { useSyncExternalStore } from 'react'
import { getWebAppAuthSessionSnapshot, subscribeWebAppAuthSession } from './webapp-auth'

/** The session revision to put in query keys. It changes when the Web App account changes. */
export const useWebAppAuthSession = () =>
  useSyncExternalStore(subscribeWebAppAuthSession, getWebAppAuthSessionSnapshot)
