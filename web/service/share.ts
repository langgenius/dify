import type {
  MessageFeedbackPayload,
  PostInstalledAppsByInstalledAppIdChatMessagesData,
  PostInstalledAppsByInstalledAppIdCompletionMessagesData,
  PostInstalledAppsByInstalledAppIdWorkflowsRunData,
  SimpleConversation,
} from '@dify/contracts/api/console/installed-apps/types.gen'
import type {
  PostTrialAppsByAppIdChatMessagesData,
  PostTrialAppsByAppIdCompletionMessagesData,
  PostTrialAppsByAppIdWorkflowsRunData,
} from '@dify/contracts/api/console/trial-apps/types.gen'
import type {
  PostChatMessagesData,
  PostCompletionMessagesData,
  PostWorkflowsRunData,
} from '@dify/contracts/api/web/types.gen'
import type {
  IOnCompleted,
  IOnData,
  IOnError,
  IOnMessageReplace,
  StreamCallbacks,
  StreamSender,
} from './event-stream'
import type { OnUploadProgress } from './xhr-fetch'
import type { AppConversationData, ConversationItem } from '@/models/share'
import type { HumanInputFormData as WorkflowHumanInputFormData } from '@/types/workflow'
import { zWebAppHumanInputV2SubmitPayload } from '@dify/contracts/api/web/zod.gen'
import { WEB_APP_SHARE_CODE_HEADER_NAME } from '@/config'
import {
  captureAppAccessScope,
  hasAppAccessError,
  isAppAccessError,
  isAppAccessScopeCurrent,
} from '@/features/app-access-error/state'
import { consoleClient } from './console'
import { streamEvents } from './event-stream'
import { webAppClient } from './webapp'
import { resolveWebAppAddress } from './webapp-address'
import { getOrCreateWebAppSessionId, getWebAppAccessToken } from './webapp-auth'

export const AppSourceType = {
  webApp: 'webApp',
  installedApp: 'installedApp',
  tryApp: 'tryApp',
} as const

export type AppSourceType = (typeof AppSourceType)[keyof typeof AppSourceType]

function getIsPublicAPI(appSourceType: AppSourceType) {
  return appSourceType === AppSourceType.webApp
}

/**
 * Trial apps have no conversation, meta, feedback or saved-message routes, so these calls fail
 * without a request.
 */
const unsupportedTrialAppRequest = <T = unknown>(): Promise<T> =>
  Promise.reject(new Error('This request is not available for trial apps.'))

export const stopChatMessageResponding = async (
  appId: string,
  taskId: string,
  appSourceType: AppSourceType,
  installedAppId = '',
) => {
  if (appSourceType === AppSourceType.installedApp)
    return consoleClient.installedApps.byInstalledAppId.chatMessages.byTaskId.stop.post({
      params: { installed_app_id: installedAppId, task_id: taskId },
    })
  if (appSourceType === AppSourceType.tryApp)
    return consoleClient.trialApps.byAppId.chatMessages.byTaskId.stop.post({
      params: { app_id: installedAppId, task_id: taskId },
    })
  return webAppClient.chatMessages.byTaskId.stop.post({ params: { task_id: taskId } })
}

// The app's input form builds these bodies, so they are passed through as the contract bodies.

/** Streams a chat message for a WebApp, installed app or trial app. */
export function chatMessagesSender(appSourceType: AppSourceType, appId: string): StreamSender {
  if (appSourceType === AppSourceType.installedApp)
    return (body, options) =>
      consoleClient.installedApps.byInstalledAppId.chatMessages.post(
        {
          params: { installed_app_id: appId },
          body: body as PostInstalledAppsByInstalledAppIdChatMessagesData['body'],
        },
        options,
      )
  if (appSourceType === AppSourceType.tryApp)
    return (body, options) =>
      consoleClient.trialApps.byAppId.chatMessages.post(
        { params: { app_id: appId }, body: body as PostTrialAppsByAppIdChatMessagesData['body'] },
        options,
      )
  return (body, options) =>
    webAppClient.chatMessages.post({ body: body as PostChatMessagesData['body'] }, options)
}

function completionMessagesSender(appSourceType: AppSourceType, appId: string): StreamSender {
  if (appSourceType === AppSourceType.installedApp)
    return (body, options) =>
      consoleClient.installedApps.byInstalledAppId.completionMessages.post(
        {
          params: { installed_app_id: appId },
          body: body as PostInstalledAppsByInstalledAppIdCompletionMessagesData['body'],
        },
        options,
      )
  if (appSourceType === AppSourceType.tryApp)
    return (body, options) =>
      consoleClient.trialApps.byAppId.completionMessages.post(
        {
          params: { app_id: appId },
          body: body as PostTrialAppsByAppIdCompletionMessagesData['body'],
        },
        options,
      )
  return (body, options) =>
    webAppClient.completionMessages.post(
      { body: body as PostCompletionMessagesData['body'] },
      options,
    )
}

function workflowRunSender(appSourceType: AppSourceType, appId: string): StreamSender {
  if (appSourceType === AppSourceType.installedApp)
    return (body, options) =>
      consoleClient.installedApps.byInstalledAppId.workflows.run.post(
        {
          params: { installed_app_id: appId },
          body: body as PostInstalledAppsByInstalledAppIdWorkflowsRunData['body'],
        },
        options,
      )
  if (appSourceType === AppSourceType.tryApp)
    return (body, options) =>
      consoleClient.trialApps.byAppId.workflows.run.post(
        { params: { app_id: appId }, body: body as PostTrialAppsByAppIdWorkflowsRunData['body'] },
        options,
      )
  return (body, options) =>
    webAppClient.workflows.run.post({ body: body as PostWorkflowsRunData['body'] }, options)
}

export const sendCompletionMessage = async (
  body: Record<string, unknown>,
  {
    onData,
    onCompleted,
    onError,
    onMessageReplace,
    getAbortController,
  }: {
    onData: IOnData
    onCompleted: IOnCompleted
    onError: IOnError
    onMessageReplace: IOnMessageReplace
    getAbortController?: (abortController: AbortController) => void
  },
  appSourceType: AppSourceType,
  installedAppId = '',
) => {
  const send = completionMessagesSender(appSourceType, installedAppId)
  return streamEvents((options) => send({ ...body, response_mode: 'streaming' }, options), {
    onData,
    onCompleted,
    isPublicAPI: getIsPublicAPI(appSourceType),
    onError,
    onMessageReplace,
    getAbortController,
  })
}

export const sendWorkflowMessage = async (
  body: Record<string, unknown>,
  otherOptions: StreamCallbacks,
  appSourceType: AppSourceType,
  appId = '',
) => {
  const send = workflowRunSender(appSourceType, appId)
  return streamEvents((options) => send({ ...body, response_mode: 'streaming' }, options), {
    ...otherOptions,
    isPublicAPI: getIsPublicAPI(appSourceType),
  })
}

export const stopWorkflowMessage = async (
  _appId: string,
  taskId: string,
  appSourceType: AppSourceType,
  installedAppId = '',
) => {
  if (!taskId) return
  if (appSourceType === AppSourceType.installedApp)
    return consoleClient.installedApps.byInstalledAppId.workflows.tasks.byTaskId.stop.post({
      params: { installed_app_id: installedAppId, task_id: taskId },
    })
  if (appSourceType === AppSourceType.tryApp)
    return consoleClient.trialApps.byAppId.workflows.tasks.byTaskId.stop.post({
      params: { app_id: installedAppId, task_id: taskId },
    })
  return webAppClient.workflows.tasks.byTaskId.stop.post({ params: { task_id: taskId } })
}

const selectConversation = (conversation: SimpleConversation): ConversationItem => ({
  id: conversation.id,
  name: conversation.name,
  inputs: conversation.inputs,
  introduction: conversation.introduction ?? '',
})

export const fetchConversations = async (
  appSourceType: AppSourceType,
  installedAppId = '',
  last_id?: string,
  pinned?: boolean,
  limit?: number,
) => {
  if (appSourceType === AppSourceType.installedApp) {
    const response = await consoleClient.installedApps.byInstalledAppId.conversations.get({
      params: { installed_app_id: installedAppId },
      query: {
        limit: limit || 20,
        ...(last_id ? { last_id } : {}),
        ...(pinned !== undefined ? { pinned } : {}),
      },
    })
    return { ...response, data: response.data.map(selectConversation) }
  }
  if (appSourceType === AppSourceType.webApp)
    return webAppClient.conversations.get({
      query: {
        limit: limit || 20,
        ...(last_id ? { last_id } : {}),
        ...(pinned !== undefined ? { pinned } : {}),
      },
    }) as Promise<AppConversationData>
  return unsupportedTrialAppRequest<AppConversationData>()
}

export const pinConversation = async (
  appSourceType: AppSourceType,
  installedAppId = '',
  id: string,
) => {
  if (appSourceType === AppSourceType.installedApp)
    return consoleClient.installedApps.byInstalledAppId.conversations.byCId.pin.patch({
      params: { installed_app_id: installedAppId, c_id: id },
    })
  if (appSourceType === AppSourceType.webApp)
    return webAppClient.conversations.byCId.pin.patch({ params: { c_id: id } })
  return unsupportedTrialAppRequest()
}

export const unpinConversation = async (
  appSourceType: AppSourceType,
  installedAppId = '',
  id: string,
) => {
  if (appSourceType === AppSourceType.installedApp)
    return consoleClient.installedApps.byInstalledAppId.conversations.byCId.unpin.patch({
      params: { installed_app_id: installedAppId, c_id: id },
    })
  if (appSourceType === AppSourceType.webApp)
    return webAppClient.conversations.byCId.unpin.patch({ params: { c_id: id } })
  return unsupportedTrialAppRequest()
}

export const delConversation = async (
  appSourceType: AppSourceType,
  installedAppId = '',
  id: string,
) => {
  if (appSourceType === AppSourceType.installedApp)
    return consoleClient.installedApps.byInstalledAppId.conversations.byCId.delete({
      params: { installed_app_id: installedAppId, c_id: id },
    })
  if (appSourceType === AppSourceType.webApp)
    return webAppClient.conversations.byCId.delete({ params: { c_id: id } })
  return unsupportedTrialAppRequest()
}

export const renameConversation = async (
  appSourceType: AppSourceType,
  installedAppId = '',
  id: string,
  name: string,
) => {
  if (appSourceType === AppSourceType.installedApp)
    return consoleClient.installedApps.byInstalledAppId.conversations.byCId.name.post({
      params: { installed_app_id: installedAppId, c_id: id },
      body: { name },
    })
  if (appSourceType === AppSourceType.webApp)
    return webAppClient.conversations.byCId.name.post({ params: { c_id: id }, body: { name } })
  return unsupportedTrialAppRequest()
}

export const generationConversationName = async (
  appSourceType: AppSourceType,
  installedAppId = '',
  id: string,
) => {
  if (appSourceType === AppSourceType.installedApp) {
    const response =
      await consoleClient.installedApps.byInstalledAppId.conversations.byCId.name.post({
        params: { installed_app_id: installedAppId, c_id: id },
        body: { auto_generate: true },
      })
    return selectConversation(response)
  }
  if (appSourceType === AppSourceType.webApp)
    return webAppClient.conversations.byCId.name.post({
      params: { c_id: id },
      body: { auto_generate: true },
    }) as Promise<ConversationItem>
  return unsupportedTrialAppRequest<ConversationItem>()
}

export const fetchChatList = async (
  conversationId: string,
  appSourceType: AppSourceType,
  installedAppId = '',
) => {
  if (appSourceType === AppSourceType.installedApp)
    return consoleClient.installedApps.byInstalledAppId.messages.get({
      params: { installed_app_id: installedAppId },
      query: { conversation_id: conversationId, limit: 20 },
    })
  if (appSourceType === AppSourceType.webApp)
    return webAppClient.messages.get({ query: { conversation_id: conversationId, limit: 20 } })
  return unsupportedTrialAppRequest<any>()
}

// Abandoned API interface
// export const fetchAppVariables = async () => {
//   return get(`variables`)
// }

export const fetchWebSAMLSSOUrl = async (appCode: string, redirectUrl: string) => {
  return webAppClient.enterprise.sso.samlLogin({
    query: { app_code: appCode, redirect_url: redirectUrl },
  })
}

export const fetchWebOIDCSSOUrl = async (appCode: string, redirectUrl: string) => {
  return webAppClient.enterprise.sso.oidcLogin({
    query: { app_code: appCode, redirect_url: redirectUrl },
  })
}

export const fetchWebOAuth2SSOUrl = async (appCode: string, redirectUrl: string) => {
  return webAppClient.enterprise.sso.oAuth2Login({
    query: { app_code: appCode, redirect_url: redirectUrl },
  })
}

export const fetchMembersSAMLSSOUrl = async (appCode: string, redirectUrl: string) => {
  return webAppClient.enterprise.sso.members.samlLogin({
    query: { app_code: appCode, redirect_url: redirectUrl },
  })
}

export const fetchMembersOIDCSSOUrl = async (appCode: string, redirectUrl: string) => {
  return webAppClient.enterprise.sso.members.oidcLogin({
    query: { app_code: appCode, redirect_url: redirectUrl },
  })
}

export const fetchMembersOAuth2SSOUrl = async (appCode: string, redirectUrl: string) => {
  return webAppClient.enterprise.sso.members.oAuth2Login({
    query: { app_code: appCode, redirect_url: redirectUrl },
  })
}

export const updateFeedback = async (
  { messageId, body }: { messageId: string; body: MessageFeedbackPayload },
  appSourceType: AppSourceType,
  installedAppId = '',
) => {
  if (appSourceType === AppSourceType.installedApp)
    return consoleClient.installedApps.byInstalledAppId.messages.byMessageId.feedbacks.post({
      params: { installed_app_id: installedAppId, message_id: messageId },
      body,
    })
  if (appSourceType === AppSourceType.webApp)
    return webAppClient.messages.byMessageId.feedbacks.post({
      params: { message_id: messageId },
      body,
    })
  return unsupportedTrialAppRequest()
}

export const fetchMoreLikeThis = async (
  messageId: string,
  appSourceType: AppSourceType,
  installedAppId = '',
) => {
  if (appSourceType === AppSourceType.installedApp)
    return consoleClient.installedApps.byInstalledAppId.messages.byMessageId.moreLikeThis.get({
      params: { installed_app_id: installedAppId, message_id: messageId },
      query: { response_mode: 'blocking' },
    })
  if (appSourceType === AppSourceType.webApp)
    return webAppClient.messages.byMessageId.moreLikeThis.get({
      params: { message_id: messageId },
      query: { response_mode: 'blocking' },
    })
  return unsupportedTrialAppRequest()
}

export const saveMessage = (
  messageId: string,
  appSourceType: AppSourceType,
  installedAppId = '',
) => {
  if (appSourceType === AppSourceType.installedApp)
    return consoleClient.installedApps.byInstalledAppId.savedMessages.post({
      params: { installed_app_id: installedAppId },
      body: { message_id: messageId },
    })
  if (appSourceType === AppSourceType.webApp)
    return webAppClient.savedMessages.post({ body: { message_id: messageId } })
  return unsupportedTrialAppRequest()
}

export const fetchSavedMessage = async (appSourceType: AppSourceType, installedAppId = '') => {
  if (appSourceType === AppSourceType.installedApp)
    return consoleClient.installedApps.byInstalledAppId.savedMessages.get({
      params: { installed_app_id: installedAppId },
    })
  if (appSourceType === AppSourceType.webApp) return webAppClient.savedMessages.get()
  return unsupportedTrialAppRequest()
}

export const removeMessage = (
  messageId: string,
  appSourceType: AppSourceType,
  installedAppId = '',
) => {
  if (appSourceType === AppSourceType.installedApp)
    return consoleClient.installedApps.byInstalledAppId.savedMessages.byMessageId.delete({
      params: { installed_app_id: installedAppId, message_id: messageId },
    })
  if (appSourceType === AppSourceType.webApp)
    return webAppClient.savedMessages.byMessageId.delete({ params: { message_id: messageId } })
  return unsupportedTrialAppRequest()
}

export const fetchSuggestedQuestions = async (
  messageId: string,
  appSourceType: AppSourceType,
  installedAppId = '',
) => {
  if (appSourceType === AppSourceType.installedApp)
    return consoleClient.installedApps.byInstalledAppId.messages.byMessageId.suggestedQuestions.get(
      {
        params: { installed_app_id: installedAppId, message_id: messageId },
      },
    )
  if (appSourceType === AppSourceType.tryApp)
    return consoleClient.trialApps.byAppId.messages.byMessageId.suggestedQuestions.get({
      params: { app_id: installedAppId, message_id: messageId },
    })
  return webAppClient.messages.byMessageId.suggestedQuestions.get({
    params: { message_id: messageId },
  })
}

export const audioToText = (
  appSourceType: AppSourceType,
  appId: string | undefined,
  file: File,
  signal?: AbortSignal,
): Promise<{ text: string }> => {
  if (appSourceType === AppSourceType.webApp)
    return webAppClient.audioToText.post({ body: { file } }, { signal })
  if (!appId) throw new Error('An app ID is required for console speech-to-text requests.')
  if (appSourceType === AppSourceType.installedApp)
    return consoleClient.installedApps.byInstalledAppId.audioToText.post(
      { params: { installed_app_id: appId }, body: { file } },
      { signal },
    )
  return consoleClient.trialApps.byAppId.audioToText.post(
    { params: { app_id: appId }, body: { file } },
    { signal },
  )
}

const captureRawResponse = async (
  invoke: (onRawResponse: (response: Response) => void) => Promise<unknown>,
): Promise<Response | null> => {
  let rawResponse: Response | undefined
  await invoke((response) => {
    rawResponse = response
  })
  if (!rawResponse) throw new Error('Expected a raw audio response.')
  const mime = rawResponse.headers.get('content-type')?.split(';', 1)[0]?.trim().toLowerCase()
  if (rawResponse.ok && mime === 'application/json') {
    if ((await rawResponse.json()) === null) return null
    throw new Error('Expected audio or a null result.')
  }
  return rawResponse
}

export const textToAudioStream = (
  url: string,
  appSourceType: AppSourceType,
  body: {
    streaming: boolean
    voice?: string
    message_id?: string
    text?: string | null | undefined
  },
): Promise<Response | null> => {
  if (appSourceType === AppSourceType.webApp) {
    return captureRawResponse((onRawResponse) =>
      webAppClient.textToAudio.post({ body }, { context: { onRawResponse } }),
    )
  }
  const agentId = /^\/agent\/([^/]+)\/text-to-audio$/.exec(url)?.[1]
  if (agentId) {
    return captureRawResponse((onRawResponse) =>
      consoleClient.agent.byAgentId.textToAudio.post(
        { params: { agent_id: agentId }, body: { ...body, text: body.text ?? '' } },
        { context: { onRawResponse } },
      ),
    )
  }
  const installedAppId = /^\/installed-apps\/([^/]+)\/text-to-audio$/.exec(url)?.[1]
  if (installedAppId) {
    return captureRawResponse((onRawResponse) =>
      consoleClient.installedApps.byInstalledAppId.textToAudio.post(
        { params: { installed_app_id: installedAppId }, body },
        { context: { onRawResponse } },
      ),
    )
  }
  const appId = /^\/apps\/([^/]+)\/text-to-audio$/.exec(url)?.[1]
  if (appId) {
    return captureRawResponse((onRawResponse) =>
      consoleClient.apps.byAppId.textToAudio.post(
        { params: { app_id: appId }, body: { ...body, text: body.text ?? '' } },
        { context: { onRawResponse } },
      ),
    )
  }
  const trialAppId = /^\/trial-apps\/([^/]+)\/text-to-audio$/.exec(url)?.[1]
  if (trialAppId) {
    return captureRawResponse((onRawResponse) =>
      consoleClient.trialApps.byAppId.textToAudio.post(
        { params: { app_id: trialAppId }, body },
        { context: { onRawResponse } },
      ),
    )
  }
  return Promise.reject(new Error(`Unsupported text-to-audio endpoint: ${url}`))
}

type AccessTokenResponse = { access_token: string }

const environmentPassportRequests = new Map<string, Promise<AccessTokenResponse>>()

const requestAccessToken = ({
  userId,
  appCode,
}: {
  userId?: string
  appCode: string
}): Promise<AccessTokenResponse> => {
  const headers: Record<string, string> = { [WEB_APP_SHARE_CODE_HEADER_NAME]: appCode }
  const accessToken = getWebAppAccessToken()
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`
  return webAppClient.passport.get(
    { query: userId ? { user_id: userId } : {} },
    { context: { headers } },
  )
}

export const fetchAccessToken = (params: { userId?: string; appCode: string }) => {
  const address = resolveWebAppAddress()
  if (address?.kind !== 'environment') return requestAccessToken(params)

  const environmentParams = {
    ...params,
    userId: params.userId || getOrCreateWebAppSessionId(address),
  }

  const currentRequest = environmentPassportRequests.get(address.code)
  if (currentRequest) return currentRequest

  const request = requestAccessToken(environmentParams)
  environmentPassportRequests.set(address.code, request)
  const clearRequest = () => {
    if (environmentPassportRequests.get(address.code) === request)
      environmentPassportRequests.delete(address.code)
  }
  request.then(clearRequest, clearRequest)
  return request
}

type HumanInputFormUploadTokenResponse = {
  upload_token: string
  expires_at: number
}

type HumanInputFormLocalFileUploadResponse = {
  created_at: number
  created_by: string
  extension: string
  id: string
  mime_type: string
  name: string
  preview_url: string | null
  size: number
  source_url: string
}

type HumanInputFormRemoteFileUploadResponse = {
  created_at: number
  created_by: string
  extension: string
  id: string
  mime_type: string
  name: string
  size: number
  url: string
}

type HumanInputFormLocalFileUploadParams = {
  formToken: string
  formVersion?: WorkflowHumanInputFormData['form_version']
  file: File
  onProgressCallback: (progress: number) => void
  onSuccessCallback: (res: HumanInputFormLocalFileUploadResponse) => void
  onErrorCallback: (error?: unknown) => void
}

const humanInputFormUploadTokenCache = new Map<string, HumanInputFormUploadTokenResponse>()
const UPLOAD_TOKEN_REFRESH_BUFFER_SECONDS = 30

const getHumanInputFormUploadToken = async (
  formToken: string,
  formVersion?: WorkflowHumanInputFormData['form_version'],
) => {
  const tokenPath =
    formVersion === '2'
      ? `/form/human-input/v2/${encodeURIComponent(formToken)}/upload-token`
      : `/form/human_input/${encodeURIComponent(formToken)}/upload-token`
  const cachedToken = humanInputFormUploadTokenCache.get(tokenPath)
  const now = Math.floor(Date.now() / 1000)

  if (cachedToken && cachedToken.expires_at > now + UPLOAD_TOKEN_REFRESH_BUFFER_SECONDS)
    return cachedToken.upload_token

  const params = { form_token: formToken }
  const tokenResponse: HumanInputFormUploadTokenResponse =
    formVersion === '2'
      ? await webAppClient.form.humanInput.v2.byFormToken.uploadToken.post({ params })
      : await webAppClient.form.humanInput.byFormToken.uploadToken.post({ params })
  humanInputFormUploadTokenCache.set(tokenPath, tokenResponse)
  return tokenResponse.upload_token
}

const uploadHumanInputFormFile = async (
  formToken: string,
  body: { file: File } | { url: string },
  formVersion?: WorkflowHumanInputFormData['form_version'],
  onUploadProgress?: OnUploadProgress,
) => {
  const scope = captureAppAccessScope()
  const ensureCanUpload = () => {
    if (!isAppAccessScopeCurrent(scope) || hasAppAccessError(scope))
      throw new DOMException('The form upload is no longer active.', 'AbortError')
  }
  ensureCanUpload()

  let uploadToken: string
  try {
    uploadToken = await getHumanInputFormUploadToken(formToken, formVersion)
  } catch (error) {
    if (!isAppAccessError(error)) ensureCanUpload()
    throw error
  }
  ensureCanUpload()
  const headers = { Authorization: `bearer ${uploadToken}` }
  // Remote URLs finish only after the server fetches the file.
  const context = { onUploadProgress, timeout: false as const }

  if (uploadToken.startsWith('hitl_v2_upload_')) {
    if ('url' in body)
      return webAppClient.humanInput.v2.files.remote.post({ body, headers }, { context })
    return webAppClient.humanInput.v2.files.post({ body, headers }, { context })
  }
  return webAppClient.humanInputForms.files.post({ body }, { context: { ...context, headers } })
}

export const uploadHumanInputFormLocalFile = async ({
  formToken,
  formVersion,
  file,
  onProgressCallback,
  onSuccessCallback,
  onErrorCallback,
}: HumanInputFormLocalFileUploadParams) => {
  try {
    const response = (await uploadHumanInputFormFile(
      formToken,
      { file },
      formVersion,
      ({ loaded, total }) => {
        onProgressCallback(Math.floor((loaded / total) * 100))
      },
    )) as HumanInputFormLocalFileUploadResponse

    onSuccessCallback(response)
  } catch (error) {
    onErrorCallback(error)
  }
}

export const uploadHumanInputFormRemoteFileInfo = async (
  formToken: string,
  url: string,
  formVersion?: WorkflowHumanInputFormData['form_version'],
): Promise<HumanInputFormRemoteFileUploadResponse> => {
  return uploadHumanInputFormFile(
    formToken,
    { url },
    formVersion,
  ) as Promise<HumanInputFormRemoteFileUploadResponse>
}

export const submitHumanInputForm = (
  token: string,
  data: {
    inputs: Record<string, unknown>
    action: string
  },
  formVersion?: WorkflowHumanInputFormData['form_version'],
) => {
  if (formVersion === '2') {
    return webAppClient.form.humanInput.v2.byFormToken.post({
      params: { form_token: token },
      body: zWebAppHumanInputV2SubmitPayload.parse(data),
    })
  }
  return webAppClient.form.humanInput.byFormToken.post({
    params: { form_token: token },
    body: { inputs: data.inputs, action: data.action },
  })
}
