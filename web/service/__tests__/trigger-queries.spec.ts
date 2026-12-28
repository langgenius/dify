import type { TriggerProviderApiEntity as GeneratedTriggerProvider } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ReactNode } from 'react'
import { QueryClient, QueryClientProvider, skipToken, useMutation } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import { createElement } from 'react'
import { describe, expect, it } from 'vite-plus/test'
import {
  buildTriggerSubscriptionMutationOptions,
  configureTriggerOAuthMutationOptions,
  convertToTriggerWithProvider,
  createTriggerSubscriptionBuilderMutationOptions,
  deleteTriggerOAuthMutationOptions,
  deleteTriggerSubscriptionMutationOptions,
  initiateTriggerOAuthMutationOptions,
  normalizeTriggerProvider,
  triggerOAuthConfigQueryOptions,
  triggerPluginDynamicOptionsQueryOptions,
  triggerProviderInfoQueryOptions,
  triggerSubscriptionBuilderLogsQueryOptions,
  triggerSubscriptionsQueryOptions,
  updateTriggerSubscriptionBuilderMutationOptions,
  updateTriggerSubscriptionMutationOptions,
  verifyAndUpdateTriggerSubscriptionBuilderMutationOptions,
  verifyTriggerSubscriptionMutationOptions,
} from '@/service/trigger-queries'

const { mocks, PROVIDER, SUBSCRIPTION, BUILDER } = vi.hoisted(() => {
  const PROVIDER = 'workspaces.current.triggerProvider.byProvider'
  return {
    mocks: { request: vi.fn(), policyOnSuccess: vi.fn() },
    PROVIDER,
    SUBSCRIPTION: 'workspaces.current.triggerProvider.bySubscriptionId',
    BUILDER: `${PROVIDER}.subscriptions.builder`,
  }
})

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  const respond = (path: string) => (input: never) => mocks.request(path, input)
  const consoleQuery = withConsoleResponses(
    actual.consoleQuery,
    Object.fromEntries(
      [
        `${BUILDER}.create.post`,
        `${BUILDER}.update.bySubscriptionBuilderId.post`,
        `${BUILDER}.verifyAndUpdate.bySubscriptionBuilderId.post`,
        `${BUILDER}.build.bySubscriptionBuilderId.post`,
        `${PROVIDER}.subscriptions.verify.bySubscriptionId.post`,
        `${PROVIDER}.subscriptions.oauth.authorize.get`,
        `${PROVIDER}.oauth.client.post`,
        `${PROVIDER}.oauth.client.delete`,
        `${SUBSCRIPTION}.subscriptions.delete.post`,
        `${SUBSCRIPTION}.subscriptions.update.post`,
      ].map((path) => [path, respond(path)]),
    ),
  )
  // Stand-in for a shared cache policy on one procedure: a callback and `meta` of its own.
  const withPolicy = <T extends object>(target: T, [segment, ...rest]: string[]): T =>
    new Proxy(target, {
      get(current, property, receiver) {
        const value = Reflect.get(current, property, receiver)
        if (property !== segment) return value
        if (rest.length) return withPolicy(value as object, rest)
        const meta = { alsoInvalidate: ['workspaces.current.triggers'] }
        return () => ({ ...(value as () => object)(), onSuccess: mocks.policyOnSuccess, meta })
      },
    })
  const policyPath = `${PROVIDER}.oauth.client.delete.mutationOptions`.split('.')
  return { ...actual, consoleQuery: withPolicy(consoleQuery, policyPath) }
})

const createWrapper = () => {
  const queryClient = new QueryClient({
    defaultOptions: {
      mutations: { retry: false },
    },
  })

  return ({ children }: { children: ReactNode }) =>
    createElement(QueryClientProvider, { client: queryClient }, children)
}

const generatedBuilder = {
  id: 'builder-1',
  name: 'Builder',
  credential_type: 'api-key',
  credentials: { api_key: 'secret' },
}

const normalizedBuilder = { ...generatedBuilder, workflows_in_use: 0 }

const createGeneratedTriggerProvider = (): GeneratedTriggerProvider => ({
  author: 'Dify',
  name: 'github',
  label: { en_US: 'GitHub' },
  description: { en_US: 'GitHub trigger provider' },
  tags: ['source-control'],
  events: [
    {
      name: 'issue_created',
      identity: {
        author: 'Dify',
        name: 'issue_created',
        label: { en_US: 'Issue created' },
        provider: 'github',
      },
      description: { en_US: 'Issue created event' },
      parameters: [
        {
          name: 'retry_count',
          label: { en_US: 'Retry count' },
          type: 'number',
          default: 0,
          required: false,
          multiple: false,
        },
      ],
      output_schema: {},
    },
  ],
})

beforeEach(() => {
  mocks.request.mockReset().mockResolvedValue({})
  mocks.policyOnSuccess.mockReset()
})

describe('trigger provider normalization', () => {
  it('preserves Portuguese metadata alongside the existing UI locale spelling', () => {
    const provider = createGeneratedTriggerProvider()
    provider.label = { en_US: 'Provider', pt_BR: 'Provedor' }
    const normalized = normalizeTriggerProvider(provider)

    expect(normalized.label.pt_BR).toBe('Provedor')
    expect(normalized.label['pt-BR']).toBe('Provedor')
    expect(normalized.description.pt_BR).toBe('GitHub trigger provider')
  })

  it('preserves French metadata alongside the existing UI locale spelling', () => {
    const provider = createGeneratedTriggerProvider()
    provider.label = { en_US: 'Provider', fr_FR: 'Fournisseur' }
    const normalized = normalizeTriggerProvider(provider)

    expect(normalized.label.fr_FR).toBe('Fournisseur')
    expect(normalized.label['fr-FR']).toBe('Fournisseur')
    expect(normalized.description.fr_FR).toBe('GitHub trigger provider')
  })

  it('should preserve falsy event parameter defaults', () => {
    const normalizedProvider = normalizeTriggerProvider(createGeneratedTriggerProvider())
    const triggerWithProvider = convertToTriggerWithProvider(normalizedProvider)

    expect(normalizedProvider.events[0]?.parameters[0]?.default).toBe(0)
    expect(triggerWithProvider.events[0]?.parameters[0]?.default).toBe(0)
  })
})

describe('trigger subscription builder verification', () => {
  it('should omit credentials while polling OAuth authorization', async () => {
    const { result } = renderHook(
      () => useMutation(verifyAndUpdateTriggerSubscriptionBuilderMutationOptions()),
      {
        wrapper: createWrapper(),
      },
    )

    await act(async () => {
      await result.current.mutateAsync({
        provider: 'langgenius/gmail_trigger/gmail_trigger',
        subscriptionBuilderId: 'builder-1',
      })
    })

    expect(mocks.request.mock.calls[0]?.[1]).toEqual({
      params: {
        provider: 'langgenius/gmail_trigger/gmail_trigger',
        subscription_builder_id: 'builder-1',
      },
      body: {},
    })
  })
})

describe('trigger mutation options', () => {
  const run = async <TPayload, TData>(
    options: { mutationFn?: (payload: TPayload, context: never) => Promise<TData> },
    payload: TPayload,
  ) => options.mutationFn!(payload, undefined as never)
  const params = { provider: 'github', subscription_builder_id: 'builder-1' }

  it('should send procedure inputs and return normalized responses', async () => {
    const authorized = {
      authorization_url: 'https://a.test',
      subscription_builder: generatedBuilder,
    }
    mocks.request.mockImplementation(async (path: string) => {
      if (path === `${BUILDER}.create.post`) return { subscription_builder: generatedBuilder }
      if (path === `${BUILDER}.update.bySubscriptionBuilderId.post`) return generatedBuilder
      if (path === `${PROVIDER}.subscriptions.oauth.authorize.get`) return authorized
      return { result: 'success' }
    })
    const builder = { provider: 'github', subscriptionBuilderId: 'builder-1' }

    const results = [
      await run(createTriggerSubscriptionBuilderMutationOptions(), {
        provider: 'github',
        credential_type: 'api-key',
      }),
      await run(updateTriggerSubscriptionBuilderMutationOptions(), { ...builder, name: 'New' }),
      await run(verifyAndUpdateTriggerSubscriptionBuilderMutationOptions(), {
        ...builder,
        credentials: { api_key: 'secret' },
      }),
      await run(verifyTriggerSubscriptionMutationOptions(), {
        provider: 'github',
        subscriptionId: 'sub-1',
      }),
      await run(buildTriggerSubscriptionMutationOptions(), { ...builder, name: 'Releases' }),
      await run(deleteTriggerSubscriptionMutationOptions(), 'sub-1'),
      await run(updateTriggerSubscriptionMutationOptions(), {
        subscriptionId: 'sub-1',
        name: 'New',
      }),
      await run(configureTriggerOAuthMutationOptions(), { provider: 'github', enabled: true }),
      await run(deleteTriggerOAuthMutationOptions(), 'github'),
      await run(initiateTriggerOAuthMutationOptions(), 'github'),
    ]

    expect(mocks.request.mock.calls).toEqual([
      [
        `${BUILDER}.create.post`,
        { params: { provider: 'github' }, body: { credential_type: 'api-key' } },
      ],
      [`${BUILDER}.update.bySubscriptionBuilderId.post`, { params, body: { name: 'New' } }],
      [
        `${BUILDER}.verifyAndUpdate.bySubscriptionBuilderId.post`,
        { params, body: { credentials: { api_key: 'secret' } } },
      ],
      [
        `${PROVIDER}.subscriptions.verify.bySubscriptionId.post`,
        { params: { provider: 'github', subscription_id: 'sub-1' }, body: { credentials: {} } },
      ],
      [`${BUILDER}.build.bySubscriptionBuilderId.post`, { params, body: { name: 'Releases' } }],
      [`${SUBSCRIPTION}.subscriptions.delete.post`, { params: { subscription_id: 'sub-1' } }],
      [
        `${SUBSCRIPTION}.subscriptions.update.post`,
        { params: { subscription_id: 'sub-1' }, body: { name: 'New' } },
      ],
      [
        `${PROVIDER}.oauth.client.post`,
        { params: { provider: 'github' }, body: { enabled: true } },
      ],
      [`${PROVIDER}.oauth.client.delete`, { params: { provider: 'github' } }],
      [`${PROVIDER}.subscriptions.oauth.authorize.get`, { params: { provider: 'github' } }],
    ])
    expect(results[0]).toEqual({ subscription_builder: normalizedBuilder })
    expect(results[1]).toEqual(normalizedBuilder)
    expect(results[5]).toEqual({ result: 'success' })
    expect(results[9]).toEqual({ ...authorized, subscription_builder: normalizedBuilder })
  })

  it('should keep the procedure mutation key', () => {
    expect(deleteTriggerSubscriptionMutationOptions().mutationKey?.[0]).toEqual(
      `console.${SUBSCRIPTION}.subscriptions.delete.post`.split('.'),
    )
  })

  it('should merge caller meta over the factory default without a call-site spread', () => {
    expect(verifyAndUpdateTriggerSubscriptionBuilderMutationOptions().meta).toEqual({
      errorToast: false,
    })
    expect(verifyTriggerSubscriptionMutationOptions().meta).toEqual({ errorToast: false })
    expect(configureTriggerOAuthMutationOptions().meta).toBeUndefined()
    expect(deleteTriggerSubscriptionMutationOptions({ meta: { errorToast: false } }).meta).toEqual({
      errorToast: false,
    })
    expect(initiateTriggerOAuthMutationOptions({ meta: { errorMessage: 'Failed' } }).meta).toEqual({
      errorToast: false,
      errorMessage: 'Failed',
    })
  })

  it('should keep policy meta and run policy callbacks alongside caller callbacks', async () => {
    const onSuccess = vi.fn()
    expect(deleteTriggerOAuthMutationOptions({ meta: { errorToast: false } }).meta).toEqual({
      alsoInvalidate: ['workspaces.current.triggers'],
      errorToast: false,
    })

    const { result } = renderHook(
      () => useMutation(deleteTriggerOAuthMutationOptions({ onSuccess })),
      { wrapper: createWrapper() },
    )
    await act(async () => {
      await result.current.mutateAsync('github')
    })

    expect(mocks.policyOnSuccess).toHaveBeenCalledOnce()
    expect(onSuccess.mock.calls[0]?.slice(0, 2)).toEqual([{}, 'github'])
  })
})

describe('trigger query inputs', () => {
  const isSkipped = (options: { queryFn?: unknown }) => options.queryFn === skipToken

  it('should skip id-scoped queries until every id is known and keep the enabled flag', () => {
    expect(isSkipped(triggerProviderInfoQueryOptions(''))).toBe(true)
    expect(isSkipped(triggerSubscriptionsQueryOptions(undefined))).toBe(true)
    expect(isSkipped(triggerOAuthConfigQueryOptions(undefined))).toBe(true)
    expect(isSkipped(triggerSubscriptionBuilderLogsQueryOptions('github', undefined))).toBe(true)
    expect(isSkipped(triggerSubscriptionBuilderLogsQueryOptions(undefined, 'builder-1'))).toBe(true)

    expect(isSkipped(triggerProviderInfoQueryOptions('github'))).toBe(false)
    expect(isSkipped(triggerSubscriptionsQueryOptions('github'))).toBe(false)
    expect(isSkipped(triggerOAuthConfigQueryOptions('github'))).toBe(false)
    expect(isSkipped(triggerSubscriptionBuilderLogsQueryOptions('github', 'builder-1'))).toBe(false)
    expect(triggerProviderInfoQueryOptions('github').enabled).toBe(true)
    expect(triggerOAuthConfigQueryOptions('github', false).enabled).toBe(false)
  })

  it('should skip dynamic options until every required field is set', () => {
    const payload = {
      plugin_id: 'plugin-1',
      provider: 'github',
      action: 'issue_created',
      parameter: 'repo',
      credential_id: 'credential-1',
    }
    const skipped = (override: object, enabled?: boolean) =>
      isSkipped(triggerPluginDynamicOptionsQueryOptions({ ...payload, ...override }, enabled))

    expect(skipped({})).toBe(false)
    expect(skipped({ credentials: {} })).toBe(false)
    expect(skipped({ credential_id: '' })).toBe(true)
    expect(skipped({ parameter: '', credentials: {} })).toBe(true)
    expect(triggerPluginDynamicOptionsQueryOptions(payload, false).enabled).toBe(false)
  })
})
