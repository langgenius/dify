import type { consoleClient } from '@/service/console'
import { act, screen, waitFor, within } from '@testing-library/react'
import { toast } from '@/app/notifications'
import { createHttpError } from '@/service/http-error'
import { createDeferred } from '@/test/deferred'
import { ConfigurationMethodEnum, ModelStatusEnum } from '../../declarations'
import { modelProviderDetailsQueryOptions } from '../../query-options'
import {
  createModel,
  credentials,
  dialogName,
  provider,
  providerResponse,
  renderModelList,
  summaryProvider,
} from './model-list-test-env'

const api = vi.hoisted(() => ({
  detail: vi.fn<typeof consoleClient.workspaces.current.modelProviders.get>(),
  credentials:
    vi.fn<
      typeof consoleClient.workspaces.current.modelProviders.byProvider.models.credentials.get
    >(),
  enable:
    vi.fn<typeof consoleClient.workspaces.current.modelProviders.byProvider.models.enable.patch>(),
  save: vi.fn<typeof consoleClient.workspaces.current.modelProviders.byProvider.models.post>(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.modelProviders.get': api.detail,
      'workspaces.current.modelProviders.byProvider.models.credentials.get': api.credentials,
      'workspaces.current.modelProviders.byProvider.models.post': api.save,
      'workspaces.current.modelProviders.byProvider.models.enable.patch': api.enable,
    }),
  }
})
const configureButtons = () => screen.getAllByRole('button', { name: 'common.operation.config' })
beforeEach(() => {
  api.detail.mockReset().mockResolvedValue({ data: [providerResponse] })
  api.credentials.mockReset().mockImplementation(async () => structuredClone(credentials))
  api.save.mockReset().mockResolvedValue({ result: 'success' })
  api.enable.mockReset().mockResolvedValue({ result: 'success' })
})
afterEach(() => toast.dismiss())

it('lets the keyboard collapse the expanded model list', async () => {
  const { user, onCollapse } = renderModelList()
  await user.tab()
  expect(screen.getByRole('button', { name: /modelProvider.modelsNum/ })).toHaveFocus()
  await user.keyboard('{Enter}')
  expect(onCollapse).toHaveBeenCalledOnce()
})

it('opens the settings at once and loads the provider and the credentials inside them', async () => {
  const pending = createDeferred<Awaited<ReturnType<typeof api.detail>>>()
  api.detail.mockReturnValue(pending.promise)
  const { user } = renderModelList({ currentProvider: summaryProvider })
  expect(api.detail).not.toHaveBeenCalled()
  await user.click(configureButtons()[0]!)
  const dialog = await screen.findByRole('dialog', { name: dialogName })
  expect(within(dialog).getByText('gpt-4')).toBeVisible()
  expect(within(dialog).getByRole('progressbar', { name: 'common.loading' })).toBeInTheDocument()
  await waitFor(() => expect(api.credentials).toHaveBeenCalledOnce())
  expect(api.detail).toHaveBeenCalledOnce()
  expect(screen.queryByRole('button', { name: 'common.operation.save' })).not.toBeInTheDocument()
  await act(async () => pending.resolve({ data: [providerResponse] }))
  expect(await screen.findByRole('button', { name: 'common.operation.save' })).toBeEnabled()
})

it.each([
  {
    failure: 'the provider request fails',
    fail: () =>
      api.detail.mockRejectedValueOnce(
        createHttpError(new Response(null, { status: 503 }), {
          message: 'Provider service is down',
        }),
      ),
    message: 'Provider service is down',
  },
  {
    failure: 'the credential request fails',
    fail: () =>
      api.credentials.mockRejectedValueOnce(
        createHttpError(new Response(null, { status: 503 }), { message: 'Credentials are down' }),
      ),
    message: 'Credentials are down',
  },
  {
    failure: 'the provider is missing',
    fail: () => api.detail.mockResolvedValueOnce({ data: [] }),
    message: 'common.errorBoundary.title',
  },
])(
  'explains inside the dialog that $failure, once, and retries there',
  async ({ fail, message }) => {
    fail()
    const { user } = renderModelList({ currentProvider: summaryProvider, errorToasts: true })
    await user.click(configureButtons()[0]!)
    const dialog = await screen.findByRole('dialog', { name: dialogName })
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(message)
    expect(screen.getAllByText(message)).toHaveLength(1)
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.retry' }))
    expect(
      await within(dialog).findByRole('button', { name: 'common.operation.save' }),
    ).toBeEnabled()
    expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument()
  },
)

async function openWithOutdatedProviders() {
  const failure = createHttpError(new Response(null, { status: 503 }), {
    message: 'Provider service is down',
  })
  api.detail.mockRejectedValue(failure)
  const pending = createDeferred<Awaited<ReturnType<typeof api.credentials>>>()
  api.credentials.mockReturnValueOnce(pending.promise)
  const { user, queryClient } = renderModelList({ currentProvider: summaryProvider })
  const key = modelProviderDetailsQueryOptions().queryKey
  queryClient.setQueryData(key, { data: [providerResponse] })
  await queryClient.invalidateQueries({ queryKey: key })
  await user.click(configureButtons()[0]!)
  const dialog = await screen.findByRole('dialog', { name: dialogName })
  await waitFor(() => expect(queryClient.getQueryState(key)?.error).toBe(failure))
  return { user, dialog, pending }
}

it('keeps loading the credentials when only the refresh of known providers failed', async () => {
  const { dialog, pending } = await openWithOutdatedProviders()
  expect(within(dialog).getByRole('progressbar', { name: 'common.loading' })).toBeInTheDocument()
  expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument()
  await act(async () => pending.resolve(structuredClone(credentials)))
  expect(await within(dialog).findByRole('button', { name: 'common.operation.save' })).toBeEnabled()
})

it('names and retries only the request whose answer is missing', async () => {
  const { user, dialog, pending } = await openWithOutdatedProviders()
  await act(async () =>
    pending.reject(
      createHttpError(new Response(null, { status: 503 }), { message: 'Credentials are down' }),
    ),
  )
  expect(await within(dialog).findByRole('alert')).toHaveTextContent('Credentials are down')
  const reads = api.detail.mock.calls.length
  await user.click(within(dialog).getByRole('button', { name: 'common.operation.retry' }))
  expect(await within(dialog).findByRole('button', { name: 'common.operation.save' })).toBeEnabled()
  expect(api.credentials).toHaveBeenCalledTimes(2)
  expect(api.detail).toHaveBeenCalledTimes(reads)
})

it('shows progress while it asks again for a provider missing from the answer', async () => {
  const retry = createDeferred<Awaited<ReturnType<typeof api.detail>>>()
  api.detail.mockResolvedValueOnce({ data: [] }).mockReturnValueOnce(retry.promise)
  const { user } = renderModelList({ currentProvider: summaryProvider })
  await user.click(configureButtons()[0]!)
  const dialog = await screen.findByRole('dialog', { name: dialogName })
  await user.click(await within(dialog).findByRole('button', { name: 'common.operation.retry' }))
  expect(
    await within(dialog).findByRole('progressbar', { name: 'common.loading' }),
  ).toBeInTheDocument()
  expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument()
  await act(async () => retry.resolve({ data: [providerResponse] }))
  expect(await within(dialog).findByRole('button', { name: 'common.operation.save' })).toBeEnabled()
})

it.each([
  {
    reason: 'missing permission',
    permissions: [],
    methods: [ConfigurationMethodEnum.customizableModel],
  },
  {
    reason: 'predefined models only',
    permissions: ['plugin.model_config'],
    methods: [ConfigurationMethodEnum.predefinedModel],
  },
  {
    reason: 'remote models only',
    permissions: ['plugin.model_config'],
    methods: [ConfigurationMethodEnum.fetchFromRemote],
  },
])('hides custom model actions for $reason', ({ permissions, methods }) => {
  renderModelList({ currentProvider: { ...provider, configurate_methods: methods }, permissions })
  expect(
    screen.queryByRole('button', { name: 'modelProvider.modelProvider.addModel' }),
  ).not.toBeInTheDocument()
  expect(
    screen.queryByRole('button', { name: 'modelProvider.modelProvider.auth.manageCredentials' }),
  ).not.toBeInTheDocument()
  expect(screen.getByText('gpt-4')).toBeVisible()
})

it('offers Add Model without credential management when no custom models exist', () => {
  renderModelList({ permissions: ['plugin.model_config'] })
  expect(screen.getByRole('button', { name: 'modelProvider.modelProvider.addModel' })).toBeEnabled()
  expect(
    screen.queryByRole('button', { name: 'modelProvider.modelProvider.auth.manageCredentials' }),
  ).not.toBeInTheDocument()
})

it('enables only the disabled, non-deprecated models with Enable all', async () => {
  const { user, onChange } = renderModelList({
    models: [
      createModel('active-model'),
      createModel('disabled-1', ModelStatusEnum.disabled),
      createModel('disabled-2', ModelStatusEnum.disabled),
      { ...createModel('old-model', ModelStatusEnum.disabled), deprecated: true },
    ],
  })
  await user.click(
    screen.getByRole('button', { name: 'modelProvider.modelProvider.enableAllModels' }),
  )
  await waitFor(() => expect(api.enable).toHaveBeenCalledTimes(2))
  expect(api.enable.mock.calls.map(([input]) => input?.body.model)).toEqual([
    'disabled-1',
    'disabled-2',
  ])
  await waitFor(() => expect(onChange).toHaveBeenCalledExactlyOnceWith(provider.provider))
})

it('hides Enable all when no model is disabled', () => {
  renderModelList()
  expect(
    screen.queryByRole('button', { name: 'modelProvider.modelProvider.enableAllModels' }),
  ).not.toBeInTheDocument()
})

it('saves the selected model through the real dialog, notifies its owner and closes', async () => {
  const { user, onChange } = renderModelList()
  await user.click(configureButtons()[1]!)
  await user.click(await screen.findByRole('button', { name: 'common.operation.save' }))
  await waitFor(() => expect(onChange).toHaveBeenCalledExactlyOnceWith(provider.provider))
  expect(api.save).toHaveBeenCalledExactlyOnceWith({
    params: { provider: provider.provider },
    body: {
      model: 'gpt-3.5',
      model_type: 'llm',
      config_from: 'predefined-model',
      credential_id: 'key-1',
      load_balancing: { enabled: false, configs: [] },
    },
  })
  await waitFor(() =>
    expect(screen.queryByRole('dialog', { name: dialogName })).not.toBeInTheDocument(),
  )
})
