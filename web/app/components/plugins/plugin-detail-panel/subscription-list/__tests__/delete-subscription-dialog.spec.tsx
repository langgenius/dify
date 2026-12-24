import type { AlertDialogActions } from '@langgenius/dify-ui/alert-dialog'
import type { TriggerSubscription } from '@/app/components/workflow/block-selector/types'
import { AlertDialog } from '@langgenius/dify-ui/alert-dialog'
import { useMutation } from '@tanstack/react-query'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useRef } from 'react'
import { TriggerCredentialType } from '@/app/components/workflow/block-selector/types'
import { toast } from '@/app/notifications'
import { deleteTriggerSubscriptionMutationOptions } from '@/service/trigger-queries'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { DeleteSubscriptionDialogContent } from '../delete-subscription-dialog'

const requests = vi.hoisted(() => ({ remove: vi.fn() }))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.triggerProvider.bySubscriptionId.subscriptions.delete.post':
        requests.remove,
    }),
  }
})
vi.mock('@/app/notifications', () => ({ toast: { error: vi.fn() } }))
const confirmName = 'pluginTrigger.subscription.list.item.actions.deleteConfirm.confirm'
beforeEach(() => requests.remove.mockResolvedValue({}))

function DeleteDialog({ workflowsInUse }: { workflowsInUse: number }) {
  const actionsRef = useRef<AlertDialogActions>(null)
  const { mutate, isPending } = useMutation(
    deleteTriggerSubscriptionMutationOptions({ meta: { errorToast: false } }),
  )
  const subscription: TriggerSubscription = {
    id: 'sub-1',
    name: 'Subscription One',
    provider: 'provider-1',
    credential_type: TriggerCredentialType.ApiKey,
    credentials: {},
    endpoint: '',
    parameters: {},
    properties: {},
    workflows_in_use: workflowsInUse,
  }
  return (
    <AlertDialog defaultOpen actionsRef={actionsRef}>
      <DeleteSubscriptionDialogContent
        subscription={subscription}
        deleteSubscription={mutate}
        isDeleting={isPending}
        onDeleted={() => actionsRef.current?.close()}
      />
    </AlertDialog>
  )
}

it('requires the subscription name and prevents repeated submission while deletion is pending', async () => {
  const user = userEvent.setup()
  const request = createDeferred<object>()
  requests.remove.mockReturnValue(request.promise)
  renderWithConsoleQuery(<DeleteDialog workflowsInUse={1} />)
  await user.click(screen.getByRole('button', { name: confirmName }))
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
  const user = userEvent.setup()
  requests.remove.mockRejectedValueOnce(new Error('network error'))
  renderWithConsoleQuery(<DeleteDialog workflowsInUse={0} />)
  await user.click(screen.getByRole('button', { name: confirmName }))
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith('network error'))
  expect(screen.getByRole('alertdialog')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: confirmName }))
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
})
