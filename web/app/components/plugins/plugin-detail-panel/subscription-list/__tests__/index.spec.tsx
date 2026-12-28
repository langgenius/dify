import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { SupportedCreationMethods } from '@/app/components/plugins/types'
import { consoleQuery } from '@/service/console'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { createTriggerProviderResponseFixture } from '@/test/console/trigger-plugins'
import { createDeferred } from '@/test/deferred'
import { SubscriptionList } from '../index'
import { createTriggerPluginDetail } from './trigger-plugin-fixture'

const { info, list } = vi.hoisted(() => ({ info: vi.fn(), list: vi.fn() }))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.triggerProvider.byProvider.info.get': info,
      'workspaces.current.triggerProvider.byProvider.subscriptions.list.get': list,
      'workspaces.current.triggerProvider.bySubscriptionId.subscriptions.delete.post':
        async () => ({
          result: 'success',
        }),
    }),
  }
})
const subscription = {
  id: 'sub-1',
  name: 'Subscription One',
  provider: 'provider-1',
  credential_type: 'api-key',
  credentials: {},
  endpoint: 'https://example.com',
  parameters: {},
  properties: {},
  workflows_in_use: 0,
}
const listKey =
  consoleQuery.workspaces.current.triggerProvider.byProvider.subscriptions.list.get.queryKey({
    input: { params: { provider: 'provider-1' } },
  })
function renderList(supported_creation_methods: SupportedCreationMethods[] = []) {
  const providerInfo = createTriggerProviderResponseFixture({ supported_creation_methods })
  info.mockResolvedValue(providerInfo)
  const queryClient = createConsoleQueryClient({ invalidation: createMutationInvalidation() })
  queryClient.setQueryData(
    consoleQuery.workspaces.current.triggerProvider.byProvider.info.get.queryKey({
      input: { params: { provider: 'provider-1' } },
    }),
    providerInfo,
  )
  return renderWithConsoleQuery(
    <SubscriptionList provider="provider-1" pluginDetail={createTriggerPluginDetail()} />,
    { queryClient },
  )
}
it('shows loading until the real provider subscription query supplies its cards', async () => {
  const pending = createDeferred<(typeof subscription)[]>()
  list.mockReturnValueOnce(pending.promise)
  renderList()
  expect(screen.getByRole('progressbar')).toBeInTheDocument()
  expect(screen.queryByText('Subscription One')).not.toBeInTheDocument()
  await act(async () => pending.resolve([subscription]))
  expect(await screen.findByText('Subscription One')).toBeInTheDocument()
  expect(screen.getByText(/pluginTrigger.subscription.listNum/)).toBeInTheDocument()
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  expect(list).toHaveBeenCalledWith({ params: { provider: 'provider-1' } })
})
it('omits the list header and cards for an empty response', async () => {
  list.mockResolvedValueOnce([])
  renderList()
  await waitFor(() => expect(screen.queryByRole('progressbar')).not.toBeInTheDocument())
  expect(screen.queryByText(/pluginTrigger.subscription.listNum/)).not.toBeInTheDocument()
  expect(screen.queryByText('Subscription One')).not.toBeInTheDocument()
})
it('reports a failed list instead of an empty one and loads it on retry', async () => {
  const user = userEvent.setup()
  const retried = createDeferred<(typeof subscription)[]>()
  list.mockRejectedValueOnce(new Error('unavailable')).mockReturnValueOnce(retried.promise)
  renderList([SupportedCreationMethods.MANUAL])
  expect(await screen.findByRole('alert')).toHaveTextContent('common.errorBoundary.title')
  expect(screen.queryByRole('button', { name: /createButton/ })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
  expect(screen.getByRole('alert')).toBeInTheDocument()
  await act(async () => retried.resolve([subscription]))
  expect(await screen.findByText('Subscription One')).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: /createButton/ })).toBeInTheDocument()
})
it('keeps the loaded list when a background refresh fails', async () => {
  list.mockResolvedValueOnce([subscription]).mockRejectedValueOnce(new Error('unavailable'))
  const { queryClient } = renderList()
  await screen.findByText('Subscription One')
  await act(() => queryClient.invalidateQueries({ queryKey: listKey }))
  expect(list).toHaveBeenCalledTimes(2)
  expect(screen.getByText('Subscription One')).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})
it('refreshes the list after a subscription is deleted', async () => {
  const user = userEvent.setup()
  // The list, then the read of the delete dialog, then the refresh after the deletion.
  list
    .mockResolvedValueOnce([subscription])
    .mockResolvedValueOnce([subscription])
    .mockResolvedValue([])
  renderList()
  await screen.findByText('Subscription One')
  await user.click(screen.getByRole('button', { name: 'common.operation.delete' }))
  const confirm = await screen.findByRole('button', { name: /deleteConfirm.confirm/ })
  await waitFor(() => expect(confirm).toBeEnabled())
  await user.click(confirm)
  await waitFor(() => expect(screen.queryByText('Subscription One')).not.toBeInTheDocument())
  expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
})
