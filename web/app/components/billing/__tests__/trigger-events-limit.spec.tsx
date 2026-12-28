import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import dayjs from 'dayjs'
import { TriggerEventsLimitPrompt } from '@/app/components/billing/trigger-events-limit-modal/prompt'
import { createConsoleQueryWrapper, seedFeatures } from '@/test/console/query-data'
import { render as renderWithoutRouter } from '@/test/console/render'
import { createRouterTestRenderer } from '@/test/navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'

const STORAGE_KEY = 'trigger-events-limit-dismissed'
const originalGetItem = localStorage.getItem
const originalSetItem = localStorage.setItem
const render = createRouterTestRenderer(renderWithoutRouter)

const clearDismissalStorage = () => {
  Object.defineProperty(localStorage, 'getItem', {
    value: originalGetItem,
    configurable: true,
    writable: true,
  })
  Object.defineProperty(localStorage, 'setItem', {
    value: originalSetItem,
    configurable: true,
    writable: true,
  })
  localStorage.removeItem(STORAGE_KEY)
  window.dispatchEvent(new StorageEvent('storage', { key: null, storageArea: localStorage }))
}

const renderProvider = (
  features: Parameters<typeof seedFeatures>[1] = {},
  workspaceId = 'workspace-1',
) => {
  const { wrapper: QueryWrapper, queryClient } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD' },
    currentWorkspace: { id: workspaceId },
  })
  seedFeatures(queryClient, features)
  const { wrapper: NuqsWrapper, onUrlUpdate } = createNuqsTestWrapper()
  const wrapper = ({ children: wrapperChildren }: { children: React.ReactNode }) => (
    <QueryWrapper>
      <NuqsWrapper>{wrapperChildren}</NuqsWrapper>
    </QueryWrapper>
  )

  return {
    queryClient,
    onUrlUpdate,
    ...render(<TriggerEventsLimitPrompt />, { wrapper }),
  }
}

describe('Trigger events limit prompt', () => {
  beforeEach(() => {
    clearDismissalStorage()
  })

  afterEach(() => {
    vi.restoreAllMocks()
    clearDismissalStorage()
  })

  it('updates the visible quota and closes the modal when usage drops below the limit', async () => {
    const features = {
      billing: { subscription: { plan: 'professional' as const } },
      trigger_event: { usage: 200, limit: 200, reset_date: dayjs().add(3, 'day').unix() },
    }
    const { queryClient } = renderProvider(features)

    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    act(() => {
      seedFeatures(queryClient, {
        ...features,
        trigger_event: { ...features.trigger_event, usage: 250 },
      })
    })
    expect(await screen.findByText('250')).toBeInTheDocument()

    act(() => {
      seedFeatures(queryClient, {
        ...features,
        trigger_event: { ...features.trigger_event, usage: 100 },
      })
    })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('does not show the prompt when the trigger event quota is unlimited', () => {
    renderProvider({
      billing: { subscription: { plan: 'sandbox' } },
      trigger_event: { usage: 200, limit: -1 },
    })

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('persists dismissal under one fixed key per workspace without disturbing other workspaces', async () => {
    const otherCycle = `sandbox-3000-${dayjs().endOf('month').format('YYYY-MM-DD')}`
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ 'workspace-2': otherCycle }))

    const features = {
      billing: { subscription: { plan: 'professional' as const } },
      trigger_event: { usage: 3000, limit: 3000, reset_date: dayjs().add(5, 'day').unix() },
    }
    const expectedCycle = `professional-3000-${dayjs().add(5, 'day').format('YYYY-MM-DD')}`
    const user = userEvent.setup()

    renderProvider(features, 'workspace-1')

    await waitFor(() => expect(screen.getByRole('dialog')).toBeInTheDocument())
    expect(screen.getAllByText('3000')).toHaveLength(2)

    await user.click(screen.getByRole('button', { name: 'billing.triggerLimitModal.dismiss' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)!)).toEqual({
      'workspace-1': expectedCycle,
      'workspace-2': otherCycle,
    })
    expect(
      Object.keys(localStorage).filter((key) => key.startsWith('trigger-events-limit-dismissed')),
    ).toEqual([STORAGE_KEY])
  })

  it('prompts again when the billing cycle or plan changes and overwrites the same workspace entry', async () => {
    const initialReset = dayjs().add(5, 'day')
    const nextCycleReset = dayjs().add(35, 'day')
    const features = {
      billing: { subscription: { plan: 'professional' as const } },
      trigger_event: { usage: 3000, limit: 3000, reset_date: initialReset.unix() },
    }
    const user = userEvent.setup()

    const { queryClient } = renderProvider(features)
    await waitFor(() => expect(screen.getByRole('dialog')).toBeInTheDocument())

    await user.click(screen.getByRole('button', { name: 'billing.triggerLimitModal.dismiss' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    act(() => {
      seedFeatures(queryClient, {
        ...features,
        trigger_event: { usage: 3000, limit: 3000, reset_date: nextCycleReset.unix() },
      })
    })
    expect(await screen.findByRole('dialog')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'billing.triggerLimitModal.dismiss' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)!)).toEqual({
      'workspace-1': `professional-3000-${nextCycleReset.format('YYYY-MM-DD')}`,
    })

    act(() => {
      seedFeatures(queryClient, {
        billing: { subscription: { plan: 'sandbox' } },
        trigger_event: { usage: 3000, limit: 3000, reset_date: -1 },
      })
    })
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it('isolates a corrupt workspace entry without affecting valid dismissals in other workspaces', async () => {
    const resetDate = dayjs().add(5, 'day')
    const validCycle = `professional-3000-${resetDate.format('YYYY-MM-DD')}`
    localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({
        'workspace-1': validCycle,
        'workspace-2': { broken: true },
      }),
    )
    const features = {
      billing: { subscription: { plan: 'professional' as const } },
      trigger_event: { usage: 3000, limit: 3000, reset_date: resetDate.unix() },
    }
    const user = userEvent.setup()

    const first = renderProvider(features, 'workspace-1')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    first.unmount()

    renderProvider(features, 'workspace-2')
    expect(await screen.findByRole('dialog')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'billing.triggerLimitModal.dismiss' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)!)).toEqual({
      'workspace-1': validCycle,
      'workspace-2': validCycle,
    })
  })

  it('recovers when the stored top-level value is corrupt', async () => {
    localStorage.setItem(STORAGE_KEY, 'not-valid-json')
    const resetDate = dayjs().add(5, 'day')
    const features = {
      billing: { subscription: { plan: 'professional' as const } },
      trigger_event: { usage: 3000, limit: 3000, reset_date: resetDate.unix() },
    }
    const user = userEvent.setup()

    renderProvider(features)
    expect(await screen.findByRole('dialog')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'billing.triggerLimitModal.dismiss' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)!)).toEqual({
      'workspace-1': `professional-3000-${resetDate.format('YYYY-MM-DD')}`,
    })
  })

  it('stays dismissed on this page when the browser blocks localStorage', async () => {
    const features = {
      billing: { subscription: { plan: 'professional' as const } },
      trigger_event: { usage: 200, limit: 200, reset_date: dayjs().add(3, 'day').unix() },
    }
    for (const method of ['getItem', 'setItem'] as const) {
      vi.spyOn(localStorage, method).mockImplementation(() => {
        throw new Error('Storage disabled')
      })
    }
    const user = userEvent.setup()

    const { rerender } = renderProvider(features)

    await waitFor(() => expect(screen.getByRole('dialog')).toBeInTheDocument())

    await user.click(screen.getByRole('button', { name: 'billing.triggerLimitModal.dismiss' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    rerender(<TriggerEventsLimitPrompt />)
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('closes the trigger events limit modal and opens pricing when upgrading', async () => {
    const features = {
      billing: { subscription: { plan: 'professional' as const } },
      trigger_event: { usage: 400, limit: 400, reset_date: dayjs().add(6, 'day').unix() },
    }
    const user = userEvent.setup()

    const { onUrlUpdate } = renderProvider(features)

    await waitFor(() => expect(screen.getByRole('dialog')).toBeInTheDocument())

    await user.click(screen.getByText('billing.triggerLimitModal.upgrade'))

    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled())
    expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('pricing')).toBe('open')
    expect(screen.queryByText('400')).not.toBeInTheDocument()
  })
})
