import type { ComponentProps } from 'react'
import type { TriggerSubscription } from '@/app/components/workflow/block-selector/types'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { TriggerCredentialType } from '@/app/components/workflow/block-selector/types'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { createTriggerProviderResponseFixture } from '@/test/console/trigger-plugins'
import { SubscriptionSelectorEntry } from '../selector-entry'
import { createTriggerPlugin } from './trigger-plugin-fixture'

vi.mock('@/app/notifications', async (importOriginal) => ({
  ...(await importOriginal()),
  toast: Object.assign(vi.fn(), {
    success: vi.fn(),
    error: vi.fn(),
    warning: vi.fn(),
    info: vi.fn(),
    dismiss: vi.fn(),
    update: vi.fn(),
    promise: vi.fn(),
  }),
}))

const createSubscription = (overrides: Partial<TriggerSubscription> = {}): TriggerSubscription => ({
  id: 'sub-1',
  name: 'Subscription One',
  provider: 'provider-1',
  credential_type: TriggerCredentialType.ApiKey,
  credentials: {},
  endpoint: 'https://example.com',
  parameters: {},
  properties: {},
  workflows_in_use: 0,
  ...overrides,
})

const render = (props: Omit<ComponentProps<typeof SubscriptionSelectorEntry>, 'plugin'>) => {
  const queryClient = createConsoleQueryClient()
  queryClient.setQueryData(
    consoleQuery.workspaces.current.triggerProvider.byProvider.subscriptions.list.get.queryKey({
      input: { params: { provider: 'provider-1' } },
    }),
    [createSubscription()],
  )
  queryClient.setQueryData(
    consoleQuery.workspaces.current.triggerProvider.byProvider.info.get.queryKey({
      input: { params: { provider: 'provider-1' } },
    }),
    createTriggerProviderResponseFixture(),
  )
  return renderWithConsoleQuery(
    <SubscriptionSelectorEntry plugin={createTriggerPlugin()} {...props} />,
    { queryClient },
  )
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('SubscriptionSelectorEntry', () => {
  it('should show selected subscription name when id matches', () => {
    render({ selectedId: 'sub-1', onSelect: vi.fn() })

    expect(screen.getByText('Subscription One')).toBeInTheDocument()
  })

  it('should show removed label when selected subscription is missing', () => {
    render({ selectedId: 'missing', onSelect: vi.fn() })

    expect(screen.getByText('pluginTrigger.subscription.subscriptionRemoved')).toBeInTheDocument()
  })

  it('should call onSelect and close the list after selection', async () => {
    const user = userEvent.setup()
    const onSelect = vi.fn()

    render({ onSelect })

    await user.click(
      screen.getByRole('button', { name: 'pluginTrigger.subscription.noSubscriptionSelected' }),
    )
    expect(
      await screen.findByText('pluginTrigger.subscription.selectPlaceholder'),
    ).toBeInTheDocument()
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Subscription One' }))

    expect(onSelect).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'sub-1', name: 'Subscription One' }),
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })
})
