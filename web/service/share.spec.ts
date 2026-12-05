import type { Parameters as AppParameters } from '@dify/contracts/api/console/trial-apps/types.gen'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { selectAppParameters } from '@/service/console/app-parameters-select'
import { userInputsFormToPromptVariables } from '@/utils/model-config'
import { createHttpError } from './http-error'

const request = vi.hoisted(() => vi.fn<typeof import('./base').request>())

vi.mock('./base', () => ({
  request,
}))

vi.mock('./webapp-auth', () => ({
  getOrCreateWebAppSessionId: vi.fn(() => 'webapp-session-1'),
  getWebAppAccessToken: vi.fn(() => ''),
  getWebAppAuthSessionSnapshot: vi.fn(() => 0),
}))

const {
  AppSourceType,
  fetchAccessToken,
  getUserCanAccess,
  stopChatMessageResponding,
  stopWorkflowMessage,
  pinConversation,
  unpinConversation,
  delConversation,
  renameConversation,
  saveMessage,
  removeMessage,
  updateFeedback,
  fetchMoreLikeThis,
  fetchSavedMessage,
  fetchSuggestedQuestions,
  fetchConversations,
  generationConversationName,
  fetchChatList,
  textToAudioStream,
  fetchWebSAMLSSOUrl,
  fetchWebOIDCSSOUrl,
  fetchWebOAuth2SSOUrl,
  fetchMembersSAMLSSOUrl,
  fetchMembersOIDCSSOUrl,
  fetchMembersOAuth2SSOUrl,
} = await import('./share')

const publicRequestCalls = () =>
  request.mock.calls
    .filter(([, , options]) => options?.isPublicAPI)
    .map(([url, , options]) => {
      const parsed = new URL(url)
      expect(parsed.pathname).toMatch(/^\/api\//)
      return [`${parsed.pathname.replace(/^\/api/, '')}${parsed.search}`, options?.request?.method]
    })

describe('fetchAccessToken', () => {
  const originalUrl = window.location.href
  beforeEach(() => {
    request.mockReset()
  })

  afterEach(() => window.history.replaceState({}, '', originalUrl))

  it('shares an in-flight passport request for the same environment', async () => {
    window.history.replaceState({}, '', '/environment/workflow/environment-app')
    let resolveRequest: (value: Response) => void = () => {}
    request.mockReturnValue(
      new Promise((resolve) => {
        resolveRequest = resolve
      }),
    )

    const firstRequest = fetchAccessToken({ appCode: 'environment-app' })
    const secondRequest = fetchAccessToken({ appCode: 'environment-app' })

    await vi.waitFor(() => expect(request).toHaveBeenCalledTimes(1))
    expect(publicRequestCalls()).toEqual([
      ['/environment/environment-app/passport?user_id=webapp-session-1', 'GET'],
    ])
    expect(request.mock.calls[0]?.[2]?.request?.headers.get('X-App-Code')).toBe('environment-app')

    resolveRequest(Response.json({ access_token: 'passport' }))
    await expect(Promise.all([firstRequest, secondRequest])).resolves.toEqual([
      { access_token: 'passport' },
      { access_token: 'passport' },
    ])

    request.mockResolvedValue(Response.json({ access_token: 'passport' }))
    await fetchAccessToken({ appCode: 'environment-app' })
    expect(request).toHaveBeenCalledTimes(2)
  })

  it('does not coalesce ordinary Web App passport requests', async () => {
    window.history.replaceState({}, '', '/workflow/ordinary-app')
    request.mockImplementation(async () => Response.json({ access_token: 'passport' }))

    await Promise.all([
      fetchAccessToken({ appCode: 'ordinary-app' }),
      fetchAccessToken({ appCode: 'ordinary-app' }),
    ])

    expect(publicRequestCalls()).toEqual([
      ['/passport', 'GET'],
      ['/passport', 'GET'],
    ])
  })

  it('passes an embedded user id to the environment passport', async () => {
    window.history.replaceState({}, '', '/environment/workflow/environment-app')
    request.mockResolvedValue(Response.json({ access_token: 'passport' }))

    await fetchAccessToken({ appCode: 'environment-app', userId: 'iframe-user-123' })

    expect(publicRequestCalls()).toEqual([
      ['/environment/environment-app/passport?user_id=iframe-user-123', 'GET'],
    ])
    expect(new URL(request.mock.calls[0]![2]!.request!.url).pathname).toBe(
      '/api/environment/environment-app/passport',
    )
  })

  it('starts a new environment passport request after a failure', async () => {
    window.history.replaceState({}, '', '/environment/workflow/environment-app')
    const error = createHttpError(new Response(null, { status: 401 }))
    request
      .mockRejectedValueOnce(error)
      .mockResolvedValueOnce(Response.json({ access_token: 'passport' }))

    await expect(fetchAccessToken({ appCode: 'environment-app' })).rejects.toBe(error)
    await expect(fetchAccessToken({ appCode: 'environment-app' })).resolves.toEqual({
      access_token: 'passport',
    })

    expect(request).toHaveBeenCalledTimes(2)
  })
})

describe('getUserCanAccess', () => {
  beforeEach(() => {
    request.mockReset()
    window.history.replaceState({}, '', '/chat/shared-app')
  })

  afterEach(() => window.history.replaceState({}, '', '/'))

  it.each([true, false])('preserves the installed app permission result (%s)', async (allowed) => {
    request.mockResolvedValueOnce(Response.json({ result: allowed }))
    await expect(getUserCanAccess('app & special', true)).resolves.toEqual({ result: allowed })
    const url = new URL(request.mock.calls[0]![0])
    expect(url.pathname).toBe('/console/api/enterprise/webapp/permission')
    expect(url.searchParams.get('appId')).toBe('app & special')
    expect(request.mock.calls[0]?.[2]?.request?.method).toBe('GET')
  })

  it('keeps public app access checks on the public transport', async () => {
    request.mockResolvedValueOnce(Response.json({ result: false }))
    await expect(getUserCanAccess('shared-app', false)).resolves.toEqual({ result: false })
    expect(publicRequestCalls()).toEqual([['/webapp/permission?appId=shared-app', 'GET']])
  })
})

describe('console commands shared with public apps', () => {
  beforeEach(() => {
    request
      .mockReset()
      .mockImplementation(async (_url, _init, options) =>
        options?.request?.method === 'DELETE'
          ? new Response(null, { status: 204 })
          : Response.json({ result: 'success' }),
      )
  })

  it.each([
    { source: AppSourceType.installedApp, prefix: 'installed-apps' },
    { source: AppSourceType.tryApp, prefix: 'trial-apps' },
  ])('stops chat and workflow tasks through the $source contract', async ({ source, prefix }) => {
    await stopChatMessageResponding('underlying-app', 'chat-task', source, 'selected-app')
    await stopWorkflowMessage('underlying-app', 'workflow-task', source, 'selected-app')
    expect(request.mock.calls.map(([url]) => new URL(url).pathname)).toEqual([
      `/console/api/${prefix}/selected-app/chat-messages/chat-task/stop`,
      `/console/api/${prefix}/selected-app/workflows/tasks/workflow-task/stop`,
    ])
    expect(request.mock.calls.map(([, , options]) => options?.request?.method)).toEqual([
      'POST',
      'POST',
    ])
  })

  it('keeps public task cancellation on the public transport and ignores an absent workflow task', async () => {
    window.history.replaceState({}, '', '/chat/shared-app')
    await stopChatMessageResponding('app', 'chat-task', AppSourceType.webApp)
    await stopWorkflowMessage('app', 'workflow-task', AppSourceType.webApp)
    await stopWorkflowMessage('app', '', AppSourceType.installedApp, 'installed')
    expect(publicRequestCalls()).toEqual([
      ['/chat-messages/chat-task/stop', 'POST'],
      ['/workflows/tasks/workflow-task/stop', 'POST'],
    ])
    expect(request).toHaveBeenCalledTimes(2)
    window.history.replaceState({}, '', '/')
  })

  it('uses the installed app identity for conversation commands and preserves the rename input', async () => {
    await pinConversation(AppSourceType.installedApp, 'installed-1', 'conversation-1')
    await unpinConversation(AppSourceType.installedApp, 'installed-1', 'conversation-1')
    await renameConversation(AppSourceType.installedApp, 'installed-1', 'conversation-1', '')
    await delConversation(AppSourceType.installedApp, 'installed-1', 'conversation-1')
    expect(
      request.mock.calls.map(([url, , options]) => [
        new URL(url).pathname,
        options?.request?.method,
      ]),
    ).toEqual([
      ['/console/api/installed-apps/installed-1/conversations/conversation-1/pin', 'PATCH'],
      ['/console/api/installed-apps/installed-1/conversations/conversation-1/unpin', 'PATCH'],
      ['/console/api/installed-apps/installed-1/conversations/conversation-1/name', 'POST'],
      ['/console/api/installed-apps/installed-1/conversations/conversation-1', 'DELETE'],
    ])
    expect(await request.mock.calls[2]?.[2]?.request?.json()).toEqual({ name: '' })
  })

  it('saves and removes messages in the installed app scope', async () => {
    await saveMessage('message-1', AppSourceType.installedApp, 'installed-1')
    await removeMessage('message-1', AppSourceType.installedApp, 'installed-1')
    expect(
      request.mock.calls.map(([url, , options]) => [
        new URL(url).pathname,
        options?.request?.method,
      ]),
    ).toEqual([
      ['/console/api/installed-apps/installed-1/saved-messages', 'POST'],
      ['/console/api/installed-apps/installed-1/saved-messages/message-1', 'DELETE'],
    ])
    expect(await request.mock.calls[0]?.[2]?.request?.json()).toEqual({ message_id: 'message-1' })
  })

  it('propagates rejected console requests without retrying through the public API', async () => {
    const error = new Error('offline')
    request.mockRejectedValueOnce(error)
    await expect(
      stopWorkflowMessage('app', 'task', AppSourceType.installedApp, 'installed'),
    ).rejects.toThrow('offline')
    expect(request).toHaveBeenCalledOnce()
  })
})

describe('console message queries and feedback', () => {
  beforeEach(() => {
    request.mockReset()
  })

  it.each([
    { source: AppSourceType.installedApp, prefix: 'installed-apps' },
    { source: AppSourceType.tryApp, prefix: 'trial-apps' },
  ])('loads suggested questions for the selected $source message', async ({ source, prefix }) => {
    request.mockResolvedValueOnce(Response.json({ data: ['What next?'] }))
    await expect(fetchSuggestedQuestions('message-1', source, 'selected-app')).resolves.toEqual({
      data: ['What next?'],
    })
    expect(new URL(request.mock.calls[0]![0]).pathname).toBe(
      `/console/api/${prefix}/selected-app/messages/message-1/suggested-questions`,
    )
  })

  it('reads saved messages and requests more-like-this in blocking mode', async () => {
    request.mockResolvedValueOnce(Response.json({ data: [] }))
    await expect(fetchSavedMessage(AppSourceType.installedApp, 'installed-1')).resolves.toEqual({
      data: [],
    })
    expect(new URL(request.mock.calls[0]![0]).pathname).toBe(
      '/console/api/installed-apps/installed-1/saved-messages',
    )
    request.mockResolvedValueOnce(Response.json({ answer: 'Another answer' }))
    await expect(
      fetchMoreLikeThis('message-1', AppSourceType.installedApp, 'installed-1'),
    ).resolves.toEqual({ answer: 'Another answer' })
    const url = new URL(request.mock.calls[1]![0])
    expect(url.pathname).toBe(
      '/console/api/installed-apps/installed-1/messages/message-1/more-like-this',
    )
    expect(url.searchParams.get('response_mode')).toBe('blocking')
  })

  it('preserves cleared feedback and intentional empty comments', async () => {
    request.mockResolvedValueOnce(Response.json({ result: 'success' }))
    await updateFeedback(
      { messageId: 'message-1', body: { rating: null, content: '' } },
      AppSourceType.installedApp,
      'installed-1',
    )
    expect(new URL(request.mock.calls[0]![0]).pathname).toBe(
      '/console/api/installed-apps/installed-1/messages/message-1/feedbacks',
    )
    expect(await request.mock.calls[0]?.[2]?.request?.json()).toEqual({ rating: null, content: '' })
  })

  it('keeps suggested questions and feedback for public apps on the public transport', async () => {
    window.history.replaceState({}, '', '/chat/shared-app')
    request
      .mockResolvedValueOnce(Response.json({ data: [] }))
      .mockResolvedValueOnce(Response.json({ result: 'success' }))
    await fetchSuggestedQuestions('message-1', AppSourceType.webApp)
    await updateFeedback({ messageId: 'message-1', body: { rating: 'like' } }, AppSourceType.webApp)
    expect(publicRequestCalls()).toEqual([
      ['/messages/message-1/suggested-questions', 'GET'],
      ['/messages/message-1/feedbacks', 'POST'],
    ])
    expect(await request.mock.calls[1]?.[2]?.request?.json()).toEqual({ rating: 'like' })
    window.history.replaceState({}, '', '/')
  })
})

it('adapts nullable installed-app conversation introductions and preserves pagination filters', async () => {
  request.mockReset()
  const conversation = {
    id: 'conversation-1',
    name: '',
    inputs: {},
    status: 'normal',
    introduction: null,
  }
  request.mockResolvedValueOnce(Response.json({ data: [conversation], has_more: false, limit: 10 }))
  const result = await fetchConversations(
    AppSourceType.installedApp,
    'installed-1',
    'cursor-1',
    false,
    10,
  )
  expect(result).toEqual({
    data: [{ id: 'conversation-1', name: '', inputs: {}, introduction: '' }],
    has_more: false,
    limit: 10,
  })
  const url = new URL(request.mock.calls[0]![0])
  expect(url.pathname).toBe('/console/api/installed-apps/installed-1/conversations')
  expect(Object.fromEntries(url.searchParams)).toEqual({
    last_id: 'cursor-1',
    pinned: 'false',
    limit: '10',
  })
  request.mockResolvedValueOnce(Response.json(conversation))
  await expect(
    generationConversationName(AppSourceType.installedApp, 'installed-1', 'conversation-1'),
  ).resolves.toEqual(result.data[0])
  expect(await request.mock.calls[1]?.[2]?.request?.json()).toEqual({ auto_generate: true })
})

it('loads installed-app initial chat history without sending the old ignored cursor', async () => {
  request.mockReset().mockResolvedValueOnce(Response.json({ data: [], has_more: false, limit: 20 }))
  await expect(
    fetchChatList('conversation-1', AppSourceType.installedApp, 'installed-1'),
  ).resolves.toEqual({ data: [], has_more: false, limit: 20 })
  const url = new URL(request.mock.calls[0]![0])
  expect(url.pathname).toBe('/console/api/installed-apps/installed-1/messages')
  expect(Object.fromEntries(url.searchParams)).toEqual({
    conversation_id: 'conversation-1',
    limit: '20',
  })
})

it('preserves input defaults when adapting app parameters to UI config', () => {
  const numberDefaults = [0, 42, -7.123456, '12.5']
  const fileDefault = {
    id: 'default-file',
    name: 'default.txt',
    size: 128,
    type: 'text/plain',
    progress: 100,
    supportFileType: 'document',
    transferMethod: 'local_file',
    uploadedId: 'default-upload',
  }
  const fileListDefault = [
    fileDefault,
    {
      ...fileDefault,
      id: 'remote-file',
      name: 'remote.txt',
      transferMethod: 'remote_url',
      uploadedId: '',
      url: 'https://example.com/remote.txt',
    },
  ]
  const parameters: AppParameters = {
    opening_statement: null,
    suggested_questions: ['Next question'],
    suggested_questions_after_answer: { enabled: false },
    annotation_reply: {},
    file_upload: { enabled: false },
    more_like_this: {},
    retriever_resource: {},
    sensitive_word_avoidance: {},
    speech_to_text: { enabled: false },
    text_to_speech: {},
    system_parameters: {
      audio_file_size_limit: 1,
      file_size_limit: 2,
      image_file_size_limit: 3,
      video_file_size_limit: 4,
      workflow_file_upload_limit: 5,
    },
    user_input_form: [
      {
        'text-input': {
          variable: 'topic',
          label: 'Topic',
          default: '',
          required: false,
          max_length: 0,
        },
      },
      {
        checkbox: {
          variable: 'include_details',
          label: 'Details',
          default: false,
          required: false,
        },
      },
      ...numberDefaults.map((defaultValue, index) => ({
        number: {
          variable: `count_${index}`,
          label: `Count ${index}`,
          default: defaultValue,
          required: false,
          hide: true,
        },
      })),
      {
        file: { variable: 'attachment', label: 'Attachment', required: true, default: fileDefault },
      },
      {
        'file-list': {
          variable: 'attachments',
          label: 'Attachments',
          required: true,
          default: fileListDefault,
        },
      },
    ],
  }
  const result = selectAppParameters(parameters)
  expect(result).toMatchObject({
    opening_statement: '',
    suggested_questions: ['Next question'],
    suggested_questions_after_answer: { enabled: false },
    file_upload: { enabled: false },
    system_parameters: parameters.system_parameters,
    user_input_form: [
      { 'text-input': { variable: 'topic', default: '', required: false, max_length: 0 } },
      { checkbox: { variable: 'include_details', default: false, required: false } },
      ...numberDefaults.map((defaultValue, index) => ({
        number: {
          variable: `count_${index}`,
          default: defaultValue,
          required: false,
          hide: true,
        },
      })),
      { file: { variable: 'attachment', required: true, default: fileDefault } },
      { 'file-list': { variable: 'attachments', required: true, default: fileListDefault } },
    ],
  })
  expect(
    userInputsFormToPromptVariables(result.user_input_form)
      .filter((variable) => variable.type === 'number')
      .map((variable) => variable.default),
  ).toEqual(numberDefaults)
  expect(
    userInputsFormToPromptVariables(result.user_input_form)
      .filter((variable) => variable.type === 'file' || variable.type === 'file-list')
      .map((variable) => variable.default),
  ).toEqual([fileDefault, fileListDefault])
})

describe('public app requests through the generated WebApp client', () => {
  beforeEach(() => {
    window.history.replaceState({}, '', '/chat/shared-app')
    request
      .mockReset()
      .mockImplementation(async (_url, _init, options) =>
        options?.request?.method === 'DELETE'
          ? new Response(null, { status: 204 })
          : Response.json({ data: [], has_more: false, limit: 20 }),
      )
  })

  afterEach(() => window.history.replaceState({}, '', '/'))

  it('sends conversation commands and history reads on the public transport', async () => {
    await fetchConversations(AppSourceType.webApp, '', 'cursor-1', true, 50)
    await pinConversation(AppSourceType.webApp, '', 'conversation-1')
    await unpinConversation(AppSourceType.webApp, '', 'conversation-1')
    await renameConversation(AppSourceType.webApp, '', 'conversation-1', 'Renamed')
    await generationConversationName(AppSourceType.webApp, '', 'conversation-1')
    await delConversation(AppSourceType.webApp, '', 'conversation-1')
    await fetchChatList('conversation-1', AppSourceType.webApp)
    await fetchMoreLikeThis('message-1', AppSourceType.webApp)
    await removeMessage('message-1', AppSourceType.webApp)

    expect(publicRequestCalls()).toEqual([
      ['/conversations?limit=50&last_id=cursor-1&pinned=true', 'GET'],
      ['/conversations/conversation-1/pin', 'PATCH'],
      ['/conversations/conversation-1/unpin', 'PATCH'],
      ['/conversations/conversation-1/name', 'POST'],
      ['/conversations/conversation-1/name', 'POST'],
      ['/conversations/conversation-1', 'DELETE'],
      ['/messages?conversation_id=conversation-1&limit=20', 'GET'],
      ['/messages/message-1/more-like-this?response_mode=blocking', 'GET'],
      ['/saved-messages/message-1', 'DELETE'],
    ])
    expect(await request.mock.calls[3]?.[2]?.request?.json()).toEqual({ name: 'Renamed' })
    expect(await request.mock.calls[4]?.[2]?.request?.json()).toEqual({ auto_generate: true })
  })

  it('reads saved messages and resolves empty deletes as success', async () => {
    await fetchSavedMessage(AppSourceType.webApp)
    expect(publicRequestCalls()).toEqual([['/saved-messages', 'GET']])
  })

  it('scopes public requests to the current environment Web App address', async () => {
    window.history.replaceState({}, '', '/environment/chat/environment-app')
    await fetchSavedMessage(AppSourceType.webApp)
    expect(publicRequestCalls()).toEqual([['/environment/environment-app/saved-messages', 'GET']])
    expect(
      request.mock.calls.map(([, , options]) => new URL(options!.request!.url).pathname),
    ).toEqual(['/api/environment/environment-app/saved-messages'])
  })
})

describe('web app saved messages and trial app limits', () => {
  beforeEach(() => {
    window.history.replaceState({}, '', '/chat/shared-app')
    request.mockReset().mockImplementation(async () => Response.json({ result: 'success' }))
  })

  afterEach(() => window.history.replaceState({}, '', '/'))

  it('saves a web app message through the public contract', async () => {
    await saveMessage('message-1', AppSourceType.webApp)

    expect(publicRequestCalls()).toEqual([['/saved-messages', 'POST']])
    expect(await request.mock.calls[0]?.[2]?.request?.json()).toEqual({ message_id: 'message-1' })
  })

  it.each([
    ['fetchConversations', () => fetchConversations(AppSourceType.tryApp, 'trial-1')],
    ['pinConversation', () => pinConversation(AppSourceType.tryApp, 'trial-1', 'c-1')],
    ['unpinConversation', () => unpinConversation(AppSourceType.tryApp, 'trial-1', 'c-1')],
    ['delConversation', () => delConversation(AppSourceType.tryApp, 'trial-1', 'c-1')],
    ['renameConversation', () => renameConversation(AppSourceType.tryApp, 'trial-1', 'c-1', 'n')],
    [
      'generationConversationName',
      () => generationConversationName(AppSourceType.tryApp, 'trial-1', 'c-1'),
    ],
    ['fetchChatList', () => fetchChatList('c-1', AppSourceType.tryApp, 'trial-1')],
    [
      'updateFeedback',
      () =>
        updateFeedback(
          { messageId: 'm-1', body: { rating: 'like' } },
          AppSourceType.tryApp,
          'trial-1',
        ),
    ],
    ['fetchMoreLikeThis', () => fetchMoreLikeThis('m-1', AppSourceType.tryApp, 'trial-1')],
    ['saveMessage', () => saveMessage('m-1', AppSourceType.tryApp, 'trial-1')],
    ['fetchSavedMessage', () => fetchSavedMessage(AppSourceType.tryApp, 'trial-1')],
    ['removeMessage', () => removeMessage('m-1', AppSourceType.tryApp, 'trial-1')],
  ])('rejects %s for trial apps without a request', async (_name, call) => {
    await expect(call()).rejects.toThrow('not available for trial apps')
    expect(request).not.toHaveBeenCalled()
  })
})

describe('textToAudioStream', () => {
  beforeEach(() => {
    request.mockReset()
    window.history.replaceState({}, '', '/chat/shared-app')
  })

  afterEach(() => window.history.replaceState({}, '', '/'))

  it.each([
    {
      source: AppSourceType.webApp,
      url: '/text-to-audio',
      expectedPath: '/api/text-to-audio',
      isPublicAPI: true,
      expectedBody: { streaming: true, message_id: 'message-1' },
    },
    {
      source: AppSourceType.installedApp,
      url: '/installed-apps/installed-1/text-to-audio',
      expectedPath: '/console/api/installed-apps/installed-1/text-to-audio',
      isPublicAPI: false,
      expectedBody: { streaming: true, message_id: 'message-1' },
    },
    {
      source: AppSourceType.installedApp,
      url: '/apps/app-1/text-to-audio',
      expectedPath: '/console/api/apps/app-1/text-to-audio',
      isPublicAPI: false,
      expectedBody: { streaming: true, message_id: 'message-1', text: '' },
    },
    {
      source: AppSourceType.tryApp,
      url: '/trial-apps/trial-1/text-to-audio',
      expectedPath: '/console/api/trial-apps/trial-1/text-to-audio',
      isPublicAPI: false,
      expectedBody: { streaming: true, message_id: 'message-1' },
    },
  ])(
    'returns the streamed $source audio response through the generated client ($url)',
    async ({ source, url, expectedPath, isPublicAPI, expectedBody }) => {
      const audio = new Response(new Blob(['audio']), { headers: { 'content-type': 'audio/mpeg' } })
      request.mockResolvedValueOnce(audio)
      const body = { streaming: true, message_id: 'message-1' }

      await expect(textToAudioStream(url, source, body)).resolves.toBe(audio)
      expect(request).toHaveBeenCalledOnce()
      const [calledUrl, , options] = request.mock.calls[0]!
      expect(new URL(calledUrl).pathname).toBe(expectedPath)
      expect(options?.fetchCompat).toBe(true)
      expect(Boolean(options?.isPublicAPI)).toBe(isPublicAPI)
      expect(options?.request?.method).toBe('POST')
      await expect(options?.request?.json()).resolves.toEqual(expectedBody)
    },
  )

  it('rejects unsupported text-to-audio endpoints without making a request', async () => {
    await expect(
      textToAudioStream('/unknown/text-to-audio', AppSourceType.installedApp, { streaming: true }),
    ).rejects.toThrow('Unsupported text-to-audio endpoint')
    expect(request).not.toHaveBeenCalled()
  })
})

describe('web app SSO login URLs', () => {
  beforeEach(() => {
    request.mockReset().mockImplementation(async () => Response.json({ url: 'https://idp' }))
  })

  it.each([
    ['SAML', fetchWebSAMLSSOUrl, '/enterprise/sso/saml/login'],
    ['OIDC', fetchWebOIDCSSOUrl, '/enterprise/sso/oidc/login'],
    ['OAuth2', fetchWebOAuth2SSOUrl, '/enterprise/sso/oauth2/login'],
    ['member SAML', fetchMembersSAMLSSOUrl, '/enterprise/sso/members/saml/login'],
    ['member OIDC', fetchMembersOIDCSSOUrl, '/enterprise/sso/members/oidc/login'],
    ['member OAuth2', fetchMembersOAuth2SSOUrl, '/enterprise/sso/members/oauth2/login'],
  ])('requests the %s login URL on the public API', async (_name, fetchUrl, path) => {
    await expect(fetchUrl('app-code', 'https://dify.test/chat/app?x=1')).resolves.toEqual({
      url: 'https://idp',
    })

    const query = new URLSearchParams({
      app_code: 'app-code',
      redirect_url: 'https://dify.test/chat/app?x=1',
    })
    expect(publicRequestCalls()).toEqual([[`${path}?${query}`, 'GET']])
  })
})
