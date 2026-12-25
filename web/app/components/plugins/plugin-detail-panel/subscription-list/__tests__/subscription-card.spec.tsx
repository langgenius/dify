import type { TriggerSubscription } from '@/app/components/workflow/block-selector/types'
import { createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { TriggerCredentialType } from '@/app/components/workflow/block-selector/types'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { DeleteSubscriptionDialog } from '../delete-subscription-dialog'
import SubscriptionCard from '../subscription-card'
import { createTriggerPluginDetail } from './trigger-plugin-fixture'

vi.mock('@/app/notifications', () => ({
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

setupFakeApi({
  console: {
    workspaces: {
      current: {
        triggerProvider: {
          byProvider: { subscriptions: { list: { get: () => [createSubscription()] } } },
        },
      },
    },
  },
})

beforeEach(() => {
  vi.clearAllMocks()
})

function Card({ data = createSubscription() }: { data?: TriggerSubscription }) {
  const [deleteDialog] = useState(() => createAlertDialogHandle<TriggerSubscription>())
  return (
    <>
      <SubscriptionCard
        data={data}
        deleteDialog={deleteDialog}
        pluginDetail={createTriggerPluginDetail()}
      />
      <DeleteSubscriptionDialog handle={deleteDialog} provider={data.provider} />
    </>
  )
}

describe('SubscriptionCard', () => {
  it('should render subscription name and endpoint', () => {
    render(<Card />)

    expect(screen.getByText('Subscription One')).toBeInTheDocument()
    expect(screen.getByText('https://example.com')).toBeInTheDocument()
  })

  it('should render used-by text when workflows are present', () => {
    render(<Card data={createSubscription({ workflows_in_use: 2 })} />)

    expect(
      screen.getByText(/pluginTrigger\.subscription\.list\.item\.usedByNum/),
    ).toBeInTheDocument()
  })

  it('should open delete confirmation when delete action is clicked', async () => {
    const user = userEvent.setup()
    render(<Card />)

    await user.click(screen.getByRole('button', { name: 'common.operation.delete' }))

    expect(
      screen.getByText(/pluginTrigger\.subscription\.list\.item\.actions\.deleteConfirm\.title/),
    ).toBeInTheDocument()
  })

  it('should open edit modal when edit action is clicked', async () => {
    const user = userEvent.setup()
    render(<Card />)

    await user.click(screen.getByRole('button', { name: 'common.operation.edit' }))

    expect(
      screen.getByText(/pluginTrigger\.subscription\.list\.item\.actions\.edit\.title/),
    ).toBeInTheDocument()
  })
})
