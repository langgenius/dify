import type { TriggerSubscription } from '@/app/components/workflow/block-selector/types'
import { AlertDialogTrigger, createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { TriggerCredentialType } from '@/app/components/workflow/block-selector/types'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { createDeferred } from '@/test/deferred'
import { DeleteSubscriptionDialog } from '../delete-subscription-dialog'

const requests = vi.hoisted(() => ({ remove: vi.fn(), list: vi.fn() }))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.triggerProvider.bySubscriptionId.subscriptions.delete.post':
        requests.remove,
      'workspaces.current.triggerProvider.byProvider.subscriptions.list.get': requests.list,
    }),
  }
})
vi.mock('@/app/notifications', () => ({ toast: { error: vi.fn() } }))
const confirmName = 'pluginTrigger.subscription.list.item.actions.deleteConfirm.confirm'
const confirm = () => screen.findByRole('button', { name: confirmName })
const cachedSubscription: TriggerSubscription = {
  id: 'sub-1',
  name: 'Subscription One',
  provider: 'provider-1',
  credential_type: TriggerCredentialType.ApiKey,
  credentials: {},
  endpoint: '',
  parameters: {},
  properties: {},
  workflows_in_use: 0,
}
const respondWithUsage = (workflowsInUse: number) =>
  requests.list.mockResolvedValue([{ ...cachedSubscription, workflows_in_use: workflowsInUse }])
beforeEach(() => {
  requests.remove.mockResolvedValue({})
  respondWithUsage(0)
})

const listKey =
  consoleQuery.workspaces.current.triggerProvider.byProvider.subscriptions.list.get.queryKey({
    input: { params: { provider: 'provider-1' } },
  })
function seedCachedList() {
  const queryClient = createConsoleQueryClient()
  queryClient.setQueryData(listKey, [cachedSubscription])
  return queryClient
}

function renderDialog(options?: Parameters<typeof renderWithConsoleQuery>[1]) {
  const user = userEvent.setup()
  const handle = createAlertDialogHandle<TriggerSubscription>()
  const { queryClient } = renderWithConsoleQuery(
    <>
      <AlertDialogTrigger handle={handle} payload={cachedSubscription}>
        Delete
      </AlertDialogTrigger>
      <DeleteSubscriptionDialog handle={handle} provider="provider-1" />
    </>,
    options,
  )
  const open = () => user.click(screen.getByRole('button', { name: 'Delete' }))
  return { handle, open, queryClient, user }
}
async function openDialog(options?: Parameters<typeof renderWithConsoleQuery>[1]) {
  const dialog = renderDialog(options)
  await dialog.open()
  return dialog
}

it('requires the subscription name and prevents repeated submission while deletion is pending', async () => {
  const request = createDeferred<object>()
  requests.remove.mockReturnValue(request.promise)
  respondWithUsage(1)
  const { user } = await openDialog()
  await waitFor(async () => expect(await confirm()).toBeEnabled())
  await user.click(await confirm())
  expect(requests.remove).not.toHaveBeenCalled()
  expect(toast.error).toHaveBeenCalledWith(
    'pluginTrigger.subscription.list.item.actions.deleteConfirm.confirmInputWarning',
  )
  const input = screen.getByRole('textbox', { name: /confirmInputTip/ })
  await user.type(input, 'Subscription One{Enter}')
  await waitFor(() => expect(requests.remove).toHaveBeenCalledOnce())
  expect(screen.getByRole('button', { name: 'common.operation.cancel' })).toBeDisabled()
  await user.type(input, '{Enter}')
  expect(requests.remove).toHaveBeenCalledExactlyOnceWith({ params: { subscription_id: 'sub-1' } })
  expect(screen.getByRole('alertdialog')).toBeInTheDocument()
  request.resolve({})
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
})

it('reports a failed deletion and allows retry without closing', async () => {
  requests.remove.mockRejectedValueOnce(new Error('network error'))
  const { user } = await openDialog()
  await waitFor(async () => expect(await confirm()).toBeEnabled())
  await user.click(await confirm())
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith('network error'))
  expect(screen.getByRole('alertdialog')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: confirmName }))
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
})

it('asks for the name when a workflow started using the subscription after the list was read', async () => {
  const request = createDeferred<TriggerSubscription[]>()
  requests.list.mockReturnValue(request.promise)
  const { queryClient, user } = await openDialog({ queryClient: seedCachedList() })
  expect(queryClient.getQueryData(listKey)).toHaveLength(1)
  expect(await confirm()).toBeDisabled()

  request.resolve([{ ...cachedSubscription, workflows_in_use: 1 }])
  expect(await screen.findByRole('textbox', { name: /confirmInputTip/ })).toBeVisible()
  await user.click(await confirm())
  expect(requests.remove).not.toHaveBeenCalled()
})

it('offers a retry instead of deleting when the usage cannot be read', async () => {
  requests.list.mockRejectedValueOnce(new Error('unavailable'))
  const { user } = await openDialog({ queryClient: seedCachedList() })
  expect(await screen.findByRole('alert')).toHaveTextContent('common.errorBoundary.title')
  expect(await confirm()).toBeDisabled()

  await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
  await waitFor(async () => expect(await confirm()).toBeEnabled())
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

it('uses the usage of the subscription it shows when another one is opened in the same dialog', async () => {
  const second = {
    ...cachedSubscription,
    id: 'sub-2',
    name: 'Subscription Two',
    workflows_in_use: 3,
  }
  requests.list.mockResolvedValue([cachedSubscription, second])
  const { handle, user } = await openDialog()
  await waitFor(async () => expect(await confirm()).toBeEnabled())

  act(() => handle.openWithPayload(second))
  expect(await screen.findByText(/Subscription Two/)).toBeVisible()
  await waitFor(async () => expect(await confirm()).toBeEnabled())
  await user.click(await confirm())
  expect(requests.remove).not.toHaveBeenCalled()
  expect(screen.getByRole('textbox', { name: /confirmInputTip/ })).toBeVisible()
})

it('asks for the name once a later read finds a workflow using the subscription', async () => {
  const { queryClient } = await openDialog()
  await waitFor(async () => expect(await confirm()).toBeEnabled())
  respondWithUsage(1)
  await queryClient.refetchQueries({ queryKey: listKey })
  expect(await screen.findByRole('textbox', { name: /confirmInputTip/ })).toBeVisible()
})

it('says that the subscription is gone instead of offering to delete it', async () => {
  requests.list.mockResolvedValue([])
  await openDialog({ queryClient: seedCachedList() })
  expect(await screen.findByText('pluginTrigger.subscription.subscriptionRemoved')).toBeVisible()
  expect(await confirm()).toBeDisabled()
})

it('does not accept a read that was already under way when it opened', async () => {
  const earlier = createDeferred<TriggerSubscription[]>()
  const { open, queryClient } = renderDialog({ queryClient: seedCachedList() })
  respondWithUsage(1)
  requests.list.mockReturnValueOnce(earlier.promise)
  act(() => void queryClient.refetchQueries({ queryKey: listKey }))
  await waitFor(() => expect(requests.list).toHaveBeenCalledOnce())

  await open()
  await act(async () => earlier.resolve([cachedSubscription]))
  expect(await screen.findByRole('textbox', { name: /confirmInputTip/ })).toBeVisible()
  expect(requests.list).toHaveBeenCalledTimes(2)
})
