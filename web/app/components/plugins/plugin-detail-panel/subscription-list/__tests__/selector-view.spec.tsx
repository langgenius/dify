import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { consoleQuery } from '@/service/console'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { createTriggerProviderResponseFixture } from '@/test/console/trigger-plugins'
import { createDeferred } from '@/test/deferred'
import { SubscriptionSelectorView } from '../selector-view'
import { createTriggerPlugin } from './trigger-plugin-fixture'

const requests = vi.hoisted(() => ({ info: vi.fn(), list: vi.fn(), remove: vi.fn() }))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.triggerProvider.byProvider.info.get': requests.info,
      'workspaces.current.triggerProvider.byProvider.subscriptions.list.get': requests.list,
      'workspaces.current.triggerProvider.bySubscriptionId.subscriptions.delete.post':
        requests.remove,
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
function Caller({ initiallySelected = false }) {
  const [selected, setSelected] = useState(initiallySelected ? subscription : { id: '', name: '' })
  return (
    <>
      <output aria-label="Selected subscription">
        {selected.id ? `${selected.id}: ${selected.name}` : 'None'}
      </output>
      <SubscriptionSelectorView
        plugin={createTriggerPlugin()}
        selectedId={selected.id}
        onSelect={setSelected}
      />
    </>
  )
}
function renderSelector(initiallySelected = false) {
  const queryClient = createConsoleQueryClient({ invalidation: createMutationInvalidation() })
  queryClient.setQueryData(
    consoleQuery.workspaces.current.triggerProvider.byProvider.info.get.queryKey({
      input: { params: { provider: 'provider-1' } },
    }),
    createTriggerProviderResponseFixture(),
  )
  return renderWithConsoleQuery(<Caller initiallySelected={initiallySelected} />, { queryClient })
}
async function confirmDeletion(user: ReturnType<typeof userEvent.setup>) {
  const confirm = await screen.findByRole('button', { name: /deleteConfirm.confirm/ })
  await waitFor(() => expect(confirm).toBeEnabled())
  await user.click(confirm)
}
/** Makes the deletion succeed, after which the server lists `remaining`. */
const removeLeaves = (remaining: (typeof subscription)[]) =>
  requests.remove.mockImplementation(async () => {
    requests.list.mockResolvedValue(remaining)
    return {}
  })
beforeEach(() => {
  requests.info.mockResolvedValue(createTriggerProviderResponseFixture())
  requests.list.mockReset().mockResolvedValue([subscription])
  requests.remove.mockReset().mockResolvedValue({})
})

it('selects a subscription loaded for the current provider', async () => {
  const user = userEvent.setup()
  renderSelector()
  await user.click(await screen.findByRole('button', { name: 'Subscription One' }))
  expect(screen.getByLabelText('Selected subscription')).toHaveTextContent(
    'sub-1: Subscription One',
  )
  expect(screen.getByText(/pluginTrigger.subscription.listNum/)).toBeInTheDocument()
  expect(requests.list).toHaveBeenCalledWith({ params: { provider: 'provider-1' } })
})
it('omits the header for an empty subscription response', async () => {
  requests.list.mockResolvedValue([])
  const { queryClient } = renderSelector()
  await waitFor(() => expect(queryClient.isFetching()).toBe(0))
  expect(screen.queryByText(/pluginTrigger.subscription.listNum/)).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Subscription One' })).not.toBeInTheDocument()
})
it('removes the deleted subscription from the live list and clears the selection', async () => {
  const user = userEvent.setup()
  removeLeaves([])
  renderSelector(true)
  await screen.findByRole('button', { name: 'Subscription One' })
  await user.click(screen.getByRole('button', { name: 'common.operation.delete' }))
  expect(await screen.findByRole('alertdialog')).toBeInTheDocument()
  expect(screen.getByLabelText('Selected subscription')).toHaveTextContent(
    'sub-1: Subscription One',
  )
  await confirmDeletion(user)
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
  await waitFor(() =>
    expect(screen.queryByRole('button', { name: 'Subscription One' })).not.toBeInTheDocument(),
  )
  expect(screen.getByLabelText('Selected subscription')).toHaveTextContent('None')
  expect(requests.remove).toHaveBeenCalledWith({ params: { subscription_id: 'sub-1' } })
})
it('keeps the selection and subscription after cancelling deletion', async () => {
  const user = userEvent.setup()
  renderSelector(true)
  await screen.findByRole('button', { name: 'Subscription One' })
  await user.click(screen.getByRole('button', { name: 'common.operation.delete' }))
  await screen.findByRole('alertdialog')
  await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
  expect(screen.getByRole('button', { name: 'Subscription One' })).toBeInTheDocument()
  expect(screen.getByLabelText('Selected subscription')).toHaveTextContent(
    'sub-1: Subscription One',
  )
  expect(requests.remove).not.toHaveBeenCalled()
})
it('deletes the row whose button opened the dialog, which stays open while deleting', async () => {
  const user = userEvent.setup()
  const second = { ...subscription, id: 'sub-2', name: 'Subscription Two' }
  const removal = createDeferred<object>()
  requests.list.mockResolvedValue([subscription, second])
  requests.remove.mockReturnValue(removal.promise)
  renderSelector()
  await screen.findByRole('button', { name: 'Subscription Two' })
  await user.click(screen.getAllByRole('button', { name: 'common.operation.delete' })[1]!)
  expect(await screen.findByRole('alertdialog')).toHaveAccessibleName(/Subscription Two/)
  await confirmDeletion(user)
  await user.keyboard('{Escape}')
  expect(screen.getByRole('alertdialog')).toBeInTheDocument()
  removal.resolve({})
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
  expect(requests.remove).toHaveBeenCalledExactlyOnceWith({ params: { subscription_id: 'sub-2' } })
})
it('keeps the selection when another subscription is deleted', async () => {
  const user = userEvent.setup()
  const second = { ...subscription, id: 'sub-2', name: 'Subscription Two' }
  requests.list.mockResolvedValue([subscription, second])
  removeLeaves([subscription])
  renderSelector(true)
  await screen.findByRole('button', { name: 'Subscription Two' })
  await user.click(screen.getAllByRole('button', { name: 'common.operation.delete' })[1]!)
  await confirmDeletion(user)
  await waitFor(() =>
    expect(screen.queryByRole('button', { name: 'Subscription Two' })).not.toBeInTheDocument(),
  )
  expect(screen.getByLabelText('Selected subscription')).toHaveTextContent(
    'sub-1: Subscription One',
  )
})
