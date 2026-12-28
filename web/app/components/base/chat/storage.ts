import { isPlainObject } from 'es-toolkit/predicate'
import { useEffect } from 'react'
import {
  createLocalStorageItem,
  createSessionStorageItem,
  isOneOf,
  useStorageValue,
} from '@/utils/storage'
import { CONVERSATION_ID_INFO, TAB_CONVERSATION_ID_INFO } from './constants'

type ConversationIdInfo = Record<string, Record<string, string>>

const getSessionStorage = (): Storage | null => {
  try {
    if (typeof window === 'undefined') return null
    return window.sessionStorage
  } catch {
    return null
  }
}

export const getChatInputDraft = (draftKey?: string) => {
  if (!draftKey) return ''

  try {
    return getSessionStorage()?.getItem(draftKey) || ''
  } catch {
    return ''
  }
}

export const setChatInputDraft = (draftKey: string | undefined, draft: string) => {
  if (!draftKey) return

  try {
    const storage = getSessionStorage()
    if (draft) storage?.setItem(draftKey, draft)
    else storage?.removeItem(draftKey)
  } catch {}
}

// Only the outer record is checked. An unusable scope must not discard the others.
const isConversationIdInfo = (stored: unknown): stored is ConversationIdInfo =>
  isPlainObject(stored)

const lastConversationIdInfoStorage = createLocalStorageItem(CONVERSATION_ID_INFO, {
  is: isConversationIdInfo,
  defaultValue: {},
})

const tabConversationIdInfoStorage = createSessionStorageItem(TAB_CONVERSATION_ID_INFO, {
  is: isConversationIdInfo,
  defaultValue: {},
})

export const webAppSidebarStateStorage = createLocalStorageItem('webappSidebarCollapse', {
  is: isOneOf('collapsed', 'expanded'),
  format: 'text',
})

const getScopeConversationIds = (conversationIdInfo: ConversationIdInfo, scopeId: string) => {
  const scopeConversationIds = conversationIdInfo[scopeId]
  return typeof scopeConversationIds === 'object' && scopeConversationIds !== null
    ? scopeConversationIds
    : undefined
}

const hasConversationId = (
  conversationIdInfo: ConversationIdInfo,
  scopeId: string,
  userId: string,
) => Object.hasOwn(getScopeConversationIds(conversationIdInfo, scopeId) ?? {}, userId)

const getConversationId = (
  conversationIdInfo: ConversationIdInfo,
  scopeId: string,
  userId: string,
) => getScopeConversationIds(conversationIdInfo, scopeId)?.[userId] ?? ''

const setConversationId = (
  conversationIdInfo: ConversationIdInfo,
  scopeId: string,
  userId: string,
  conversationId: string,
): ConversationIdInfo => ({
  ...conversationIdInfo,
  [scopeId]: {
    ...getScopeConversationIds(conversationIdInfo, scopeId),
    [userId]: conversationId,
  },
})

const removeScopeConversationIds = (
  conversationIdInfo: ConversationIdInfo,
  scopeId: string,
): ConversationIdInfo => {
  const nextConversationIdInfo = { ...conversationIdInfo }
  delete nextConversationIdInfo[scopeId]
  return nextConversationIdInfo
}

type UseConversationSelectionOptions = {
  scopeId?: string
  userId?: string
  conversationId?: string
}

const useConversationSelection = ({
  scopeId,
  userId,
  conversationId,
}: UseConversationSelectionOptions) => {
  const lastConversationIdInfo = useStorageValue(lastConversationIdInfoStorage)
  const tabConversationIdInfo = useStorageValue(tabConversationIdInfoStorage)
  const storageScopeId = scopeId ?? ''
  const storageUserId = userId || 'DEFAULT'
  const hasTabConversationId =
    !!scopeId && hasConversationId(tabConversationIdInfo, storageScopeId, storageUserId)
  const lastConversationId = scopeId
    ? getConversationId(lastConversationIdInfo, storageScopeId, storageUserId)
    : ''
  const tabConversationId = scopeId
    ? getConversationId(tabConversationIdInfo, storageScopeId, storageUserId)
    : ''

  // Seed this tab once from the cross-tab last selection. Later localStorage updates can change
  // the fallback without changing the active conversation already owned by this tab.
  useEffect(() => {
    if (!scopeId || hasTabConversationId) return

    tabConversationIdInfoStorage.set((currentConversationIdInfo) => {
      if (hasConversationId(currentConversationIdInfo, scopeId, storageUserId))
        return currentConversationIdInfo

      return setConversationId(
        currentConversationIdInfo,
        scopeId,
        storageUserId,
        lastConversationId,
      )
    })
  }, [scopeId, hasTabConversationId, lastConversationId, storageUserId])

  const handleConversationIdInfoChange = (nextConversationId: string) => {
    if (!scopeId) return

    tabConversationIdInfoStorage.set((currentConversationIdInfo) =>
      setConversationId(currentConversationIdInfo, scopeId, storageUserId, nextConversationId),
    )
    lastConversationIdInfoStorage.set((currentConversationIdInfo) =>
      setConversationId(currentConversationIdInfo, scopeId, storageUserId, nextConversationId),
    )
  }

  const removeConversationIdInfo = () => {
    if (!scopeId) return

    tabConversationIdInfoStorage.set((currentConversationIdInfo) => {
      const nextConversationIdInfo = removeScopeConversationIds(currentConversationIdInfo, scopeId)

      // An explicit empty entry keeps this tab on New Chat instead of falling back to a last
      // conversation that another tab may write after the reset.
      return setConversationId(nextConversationIdInfo, scopeId, storageUserId, '')
    })
    lastConversationIdInfoStorage.set((currentConversationIdInfo) =>
      removeScopeConversationIds(currentConversationIdInfo, scopeId),
    )
  }

  return {
    currentConversationId:
      conversationId || (hasTabConversationId ? tabConversationId : lastConversationId),
    handleConversationIdInfoChange,
    removeConversationIdInfo,
  }
}

export { useConversationSelection }
