import type { WebAppAddress } from './webapp-address'
import type { LegacyHumanInputFormData as HumanInputFormData } from '@/features/human-input/form/types'
import type { AccessMode } from '@/models/access-control'
import type { AppConversationData, AppData, AppMeta, ConversationItem } from '@/models/share'
import { ORPCError } from '@orpc/client'
import { mutationOptions, queryOptions, skipToken } from '@tanstack/react-query'
import { isNotFoundError } from './http-error'
import {
  AppSourceType,
  fetchChatList,
  fetchConversations,
  generationConversationName,
  submitHumanInputForm,
} from './share'
import { webAppQuery } from './webapp'
import { resolveWebAppAddress } from './webapp-address'
import { getWebAppAuthSessionSnapshot } from './webapp-auth'
import { selectWebAppParameters } from './webapp-parameters'

const NAME_SPACE = 'webapp'

type ShareConversationsParams = {
  appSourceType: AppSourceType
  appId?: string
  lastId?: string
  pinned?: boolean
  limit?: number
}

type ShareChatListParams = {
  conversationId: string
  appSourceType: AppSourceType
  appId?: string
}

type ShareConversationNameParams = {
  conversationId: string
  appSourceType: AppSourceType
  appId?: string
}

type ShareQueryOptions = {
  enabled?: boolean
  refetchOnWindowFocus?: boolean
  refetchOnReconnect?: boolean
}

export class EnvironmentConversationNotFoundError extends Error {
  constructor() {
    super('Environment conversation not found')
    this.name = 'EnvironmentConversationNotFoundError'
  }
}

// Keep shared dual-surface (webApp + installedApp) conversation keys here so chat hooks
// can invalidate across both transports via `shareQueryKeys.conversations`; single-surface
// WebApp queries use `webAppQuery` (scoped automatically by `withWebAppQueryScope`).
export const shareQueryKeys = {
  conversations: [NAME_SPACE, 'conversations'] as const,
  conversationList: (address: WebAppAddress | null, params: ShareConversationsParams) =>
    [NAME_SPACE, 'conversations', address, params] as const,
  chatList: (address: WebAppAddress | null, params: ShareChatListParams) =>
    [NAME_SPACE, 'chatList', address, params] as const,
  conversationName: (address: WebAppAddress | null, params: ShareConversationNameParams) =>
    [NAME_SPACE, 'conversationName', address, params] as const,
}

const getWebAppAddressContext = () => {
  const address = resolveWebAppAddress()
  return address ? { address } : undefined
}

const getWebAppQueryContext = () => ({
  ...getWebAppAddressContext(),
  authSession: getWebAppAuthSessionSnapshot(),
})

export const webAppAccessModeQueryOptions = (code: string | null) =>
  webAppQuery.webapp.accessMode.get.queryOptions({
    input: code ? { query: { appCode: code } } : skipToken,
    context: getWebAppQueryContext(),
    select: (data) => data as { accessMode: AccessMode },
    staleTime: 0, // backend change the access mode may cause the logic error. Because /permission API is no cached.
    gcTime: 0,
  })

export const webAppInfoQueryOptions = () =>
  webAppQuery.site.get.queryOptions({
    context: getWebAppQueryContext(),
    select: (data) => data as unknown as AppData,
  })

export const webAppParamsQueryOptions = (address: WebAppAddress, authSession: number) =>
  webAppQuery.parameters.get.queryOptions({
    context: { address, authSession },
    select: selectWebAppParameters,
    staleTime: 0,
    gcTime: 0,
  })

/** Account identity is independent of the legacy public-App access check in Splash. */
export const webAppAccountStatusQueryOptions = (address: WebAppAddress, authSession: number) =>
  webAppQuery.login.status.get.queryOptions({
    input: {
      query: {
        mode: 'end_user' as const,
        ...(address.kind === 'default' ? { app_code: address.code } : {}),
      },
    },
    context: { address, authSession },
    meta: { errorToast: false },
    staleTime: 0,
    gcTime: 0,
    retry: false,
  })

export const webAppMetaQueryOptions = () =>
  webAppQuery.meta.get.queryOptions({
    context: getWebAppQueryContext(),
    select: (data): AppMeta => ({
      tool_icons: (data.tool_icons ?? {}) as AppMeta['tool_icons'],
    }),
  })

export const shareConversationsQueryOptions = (
  params: ShareConversationsParams,
  options: ShareQueryOptions = {},
) => {
  const { enabled = true, refetchOnReconnect, refetchOnWindowFocus } = options
  return queryOptions({
    queryKey: shareQueryKeys.conversationList(resolveWebAppAddress(), params),
    queryFn: (): Promise<AppConversationData> =>
      fetchConversations(
        params.appSourceType,
        params.appId,
        params.lastId,
        params.pinned,
        params.limit,
      ),
    enabled:
      enabled &&
      params.appSourceType !== AppSourceType.tryApp &&
      (params.appSourceType !== AppSourceType.installedApp || !!params.appId),
    refetchOnReconnect,
    refetchOnWindowFocus,
  })
}

export const shareChatListQuery = (
  params: ShareChatListParams,
  options: ShareQueryOptions = {},
) => {
  const address = resolveWebAppAddress()
  const { enabled = true, refetchOnReconnect, refetchOnWindowFocus } = options
  return {
    queryKey: shareQueryKeys.chatList(address, params),
    queryFn: async () => {
      try {
        return await fetchChatList(params.conversationId, params.appSourceType, params.appId)
      } catch (error) {
        if (address?.kind === 'environment' && error instanceof ORPCError && error.status === 404) {
          if (error.data?.reason === 'APPDEPLOY_CONVERSATION_NOT_FOUND')
            throw new EnvironmentConversationNotFoundError()
        }
        throw error
      }
    },
    enabled:
      enabled &&
      params.appSourceType !== AppSourceType.tryApp &&
      (params.appSourceType !== AppSourceType.installedApp || !!params.appId) &&
      !!params.conversationId,
    refetchOnReconnect,
    refetchOnWindowFocus,
    // Always consider chat list data stale to ensure fresh data when switching
    // back to a conversation. This fixes issue where recent messages don't appear
    // until switching away and back again (GitHub issue #30378).
    staleTime: 0,
    // Do not retry when the conversation no longer exists server-side (either a
    // plain 404 or the environment-specific not-found error); the hook layer
    // clears the stale id. Other errors keep the default 3 retries.
    retry: (failureCount: number, error: unknown) => {
      if (isNotFoundError(error)) return false
      if (error instanceof EnvironmentConversationNotFoundError) return false
      return failureCount < 3
    },
  }
}

export const shareChatListQueryOptions = (
  params: ShareChatListParams,
  options?: ShareQueryOptions,
) => queryOptions(shareChatListQuery(params, options))

export const shareConversationNameQueryOptions = (
  params: ShareConversationNameParams,
  options: ShareQueryOptions = {},
) => {
  const { enabled = true, refetchOnReconnect, refetchOnWindowFocus } = options
  return queryOptions({
    queryKey: shareQueryKeys.conversationName(resolveWebAppAddress(), params),
    queryFn: (): Promise<ConversationItem> =>
      generationConversationName(params.appSourceType, params.appId, params.conversationId),
    enabled:
      enabled &&
      (params.appSourceType !== AppSourceType.installedApp || !!params.appId) &&
      !!params.conversationId,
    refetchOnReconnect,
    refetchOnWindowFocus,
  })
}

export const humanInputFormQueryOptions = (token: string) =>
  webAppQuery.form.humanInput.byFormToken.get.queryOptions({
    input: token ? { params: { form_token: token } } : skipToken,
    // Human-input forms are standalone token-addressed public pages, independent of WebApp accounts.
    context: getWebAppAddressContext(),
    retry: false,
    select: (data) => data as unknown as HumanInputFormData,
  })

type SubmitHumanInputFormParams = {
  token: string
  data: {
    inputs: Record<string, unknown>
    action: string
  }
}

export const submitHumanInputFormMutationOptions = () =>
  mutationOptions({
    mutationKey: [NAME_SPACE, 'submit-human-input-form'],
    mutationFn: ({ token, data }: SubmitHumanInputFormParams) => submitHumanInputForm(token, data),
  })
