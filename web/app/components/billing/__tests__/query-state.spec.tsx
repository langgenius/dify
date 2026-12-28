import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { TriggerEventsLimitPrompt } from '@/app/components/billing/trigger-events-limit-modal/prompt'
import { consoleQuery } from '@/service/console'
import {
  createConsoleQueryClient,
  createConsoleQueryWrapper,
  seedFeatures,
} from '@/test/console/query-data'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import AnnotationUsage from '../annotation-full/usage'
import Billing from '../billing-page'

vi.mock('@/service/base', () => ({
  request: vi.fn(() => new Promise(() => {})),
}))
vi.mock('../upgrade-btn', () => ({ default: () => null }))

it('shows the plan and other usage while only the storage usage is loading', async () => {
  const queryClient = createConsoleQueryClient()
  const { wrapper } = createConsoleQueryWrapper({
    queryClient,
    features: null,
    systemFeatures: { deployment_edition: 'CLOUD' },
  })
  render(<Billing />, { wrapper })
  expect(screen.getByRole('progressbar', { name: 'common.loading' })).toBeInTheDocument()
  expect(screen.queryByText('billing.plans.sandbox.name')).not.toBeInTheDocument()
  expect(
    screen.queryByRole('group', { name: 'billing.usagePage.buildApps' }),
  ).not.toBeInTheDocument()
  await act(async () => {
    seedFeatures(queryClient, {
      billing: { subscription: { plan: 'professional' } },
      apps: { size: 17, limit: 50 },
    })
  })
  const apps = await screen.findByRole('group', { name: 'billing.usagePage.buildApps' })
  expect(within(apps).getByText('17')).toBeInTheDocument()
  expect(within(apps).getByText('50')).toBeInTheDocument()
  expect(screen.getByText('billing.plans.professional.name')).toBeInTheDocument()
  expect(screen.queryByRole('progressbar', { name: 'common.loading' })).not.toBeInTheDocument()
  const getStorage = () => screen.getByRole('group', { name: 'billing.usagePage.vectorSpace' })
  expect(within(getStorage()).getByTestId('billing-quota-value').textContent).toBe('')
  expect(within(getStorage()).queryByText('billing.errors.unavailable')).not.toBeInTheDocument()
  await act(async () => {
    queryClient.setQueryData(consoleQuery.features.vectorSpace.get.queryKey(), {
      size: 256,
      limit: 900,
      usage_unknown: false,
    })
  })
  await waitFor(() => expect(within(getStorage()).getByText('256')).toBeInTheDocument())
  expect(within(getStorage()).getByText('900MB')).toBeInTheDocument()
})

it('renders annotation usage only from returned data and shows a zero limit as unlimited without usage', async () => {
  const queryClient = createConsoleQueryClient()
  const { wrapper } = createConsoleQueryWrapper({ queryClient, features: null })
  render(<AnnotationUsage />, { wrapper })
  expect(
    screen.queryByRole('group', { name: 'billing.annotatedResponse.quotaTitle' }),
  ).not.toBeInTheDocument()
  await act(async () => {
    seedFeatures(queryClient, { annotation_quota_limit: { size: 4, limit: 0 } })
  })
  const annotation = await screen.findByRole('group', {
    name: 'billing.annotatedResponse.quotaTitle',
  })
  expect(within(annotation).getByTestId('billing-quota-value').textContent).toBe(
    'billing.plansCommon.unlimited',
  )
})

function renderBillingQuotas(limit: number, usage: number) {
  const { queryClient, wrapper } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD' },
    features: {
      trigger_event: { limit, usage },
      app_runs: { limit, usage, reset_date: -1 },
      apps: { size: 4, limit: 0 },
    },
  })
  queryClient.setQueryData(consoleQuery.features.vectorSpace.get.queryKey(), {
    size: 256,
    limit: 900,
    usage_unknown: false,
  })
  render(<Billing />, { wrapper })
}

it.each([
  { limit: 0, usage: 0, now: 1, max: 1 },
  { limit: 100, usage: 25, now: 25, max: 100 },
  { limit: 100, usage: 100, now: 100, max: 100 },
  { limit: 100, usage: 120, now: 100, max: 100 },
])(
  'renders trigger event and App Runs quotas with limit $limit and usage $usage',
  async ({ limit, usage, now, max }) => {
    renderBillingQuotas(limit, usage)

    for (const name of ['billing.usagePage.triggerEvents', 'billing.usagePage.appRuns']) {
      const quota = within(await screen.findByRole('group', { name }))
      expect(quota.getByTestId('billing-quota-value')).toHaveTextContent(`${usage}/${limit}`)
      const meter = quota.getByRole('meter', { name })
      expect(meter).toHaveAttribute('aria-valuenow', String(now))
      expect(meter).toHaveAttribute('aria-valuemax', String(max))
      expect(meter).toHaveAttribute('aria-valuetext', `${usage} / ${limit}`)
      expect(quota.queryByText('billing.plansCommon.unlimited')).not.toBeInTheDocument()
    }

    const apps = within(screen.getByRole('group', { name: 'billing.usagePage.buildApps' }))
    expect(apps.getByText('billing.plansCommon.unlimited')).toBeInTheDocument()
  },
)

it('renders unlimited trigger event and App Runs quotas without a meter when limit is -1', async () => {
  renderBillingQuotas(-1, 25)

  for (const [name, value] of [
    ['billing.usagePage.triggerEvents', 'billing.plansCommon.unlimited'],
    ['billing.usagePage.appRuns', 'billing.pricing.runs.unlimited'],
  ] as const) {
    const quota = within(await screen.findByRole('group', { name }))
    expect(quota.getByTestId('billing-quota-value').textContent).toBe(value)
    expect(quota.queryByRole('meter')).not.toBeInTheDocument()
  }

  const apps = within(screen.getByRole('group', { name: 'billing.usagePage.buildApps' }))
  expect(apps.getByText('billing.plansCommon.unlimited')).toBeInTheDocument()
})

it('orders the Cloud plan usage cards as in the Billing usage design', async () => {
  renderBillingQuotas(100, 25)
  await screen.findByRole('group', { name: 'billing.usagePage.appRuns' })

  const cardNames = screen
    .getAllByRole('group')
    .map((card) => document.getElementById(card.getAttribute('aria-labelledby') ?? '')?.textContent)
  expect(cardNames).toEqual([
    'billing.usagePage.teamMembers',
    'billing.usagePage.buildApps',
    'billing.usagePage.appRuns',
    'billing.usagePage.knowledgeDocuments',
    'billing.usagePage.vectorSpace',
    'billing.usagePage.annotationQuota',
    'billing.usagePage.triggerEvents',
    'billing.usagePage.appRequestRateLimit',
    'billing.usagePage.knowledgeRequestRateLimit',
    'billing.usagePage.documentProcessing',
    'billing.usagePage.workflowExecutionQueue',
  ])
})

it.each([
  { limit: -1, value: 'billing.plansCommon.unlimited', thresholdHelp: false },
  { limit: 900, value: '< 50/900MB', thresholdHelp: true },
])(
  'explains the 50 MB storage threshold only for a limited quota ($limit)',
  async ({ limit, value, thresholdHelp }) => {
    const user = userEvent.setup()
    const { queryClient, wrapper } = createConsoleQueryWrapper({
      systemFeatures: { deployment_edition: 'CLOUD' },
      features: { billing: { subscription: { plan: 'professional' } } },
    })
    queryClient.setQueryData(consoleQuery.features.vectorSpace.get.queryKey(), {
      size: 10,
      limit,
      usage_unknown: false,
    })
    render(<Billing />, { wrapper })

    const storage = within(
      await screen.findByRole('group', { name: 'billing.usagePage.vectorSpace' }),
    )
    expect(storage.getByTestId('billing-quota-value').textContent).toBe(value)
    await user.click(storage.getByRole('button', { name: 'billing.usagePage.vectorSpace' }))
    expect(await screen.findByText('billing.usagePage.vectorSpaceTooltip')).toBeInTheDocument()
    expect(screen.queryByText('billing.usagePage.storageThresholdTooltip') !== null).toBe(
      thresholdHelp,
    )
  },
)

it('omits the App Runs card when Billing does not report App Runs', async () => {
  const { queryClient, wrapper } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD' },
    features: { trigger_event: { usage: 1, limit: 100, reset_date: -1 } },
  })
  queryClient.setQueryData(consoleQuery.features.vectorSpace.get.queryKey(), {
    size: 256,
    limit: 900,
    usage_unknown: false,
  })
  render(<Billing />, { wrapper })

  expect(
    await screen.findByRole('group', { name: 'billing.usagePage.triggerEvents' }),
  ).toBeInTheDocument()
  expect(screen.queryByRole('group', { name: 'billing.usagePage.appRuns' })).not.toBeInTheDocument()
})

it.each([
  {
    plan: 'sandbox',
    requests: '50',
    knowledgeRequests: '10',
    queue: 'standard',
    processing: 'standard',
  },
  {
    plan: 'professional',
    requests: '300',
    knowledgeRequests: '100',
    queue: 'faster',
    processing: 'priority',
  },
  {
    plan: 'team',
    requests: '600',
    knowledgeRequests: '1,000',
    queue: 'priority',
    processing: 'top-priority',
  },
] as const)(
  'shows the $plan request limits and queue priorities without usage meters',
  async ({ plan, requests, knowledgeRequests, queue, processing }) => {
    const { queryClient, wrapper } = createConsoleQueryWrapper({
      systemFeatures: { deployment_edition: 'CLOUD' },
      features: { billing: { subscription: { plan } } },
    })
    queryClient.setQueryData(consoleQuery.features.vectorSpace.get.queryKey(), {
      size: 256,
      limit: 900,
      usage_unknown: false,
    })
    render(<Billing />, { wrapper })

    for (const [name, value] of [
      ['billing.usagePage.appRequestRateLimit', `${requests}billing.usagePage.perMinute`],
      [
        'billing.usagePage.knowledgeRequestRateLimit',
        `${knowledgeRequests}billing.usagePage.perMinute`,
      ],
      [
        'billing.usagePage.workflowExecutionQueue',
        `billing.usagePage.workflowExecutionSpeed.${queue}`,
      ],
      [
        'billing.usagePage.documentProcessing',
        `billing.usagePage.documentProcessingPriority.${processing}`,
      ],
    ] as const) {
      const card = within(await screen.findByRole('group', { name }))
      expect(card.getByTestId('billing-quota-value')).toHaveTextContent(value)
      expect(card.queryByRole('meter')).not.toBeInTheDocument()
    }
  },
)

it('shows when a limited App Runs quota resets and places App Runs before knowledge documents', async () => {
  const { queryClient, wrapper } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD' },
    features: {
      app_runs: {
        usage: 412,
        limit: 500,
        reset_date: Math.floor(Date.now() / 1000) + 3 * 24 * 60 * 60,
      },
    },
  })
  queryClient.setQueryData(consoleQuery.features.vectorSpace.get.queryKey(), {
    size: 256,
    limit: 900,
    usage_unknown: false,
  })
  render(<Billing />, { wrapper })

  const appRuns = await screen.findByRole('group', { name: 'billing.usagePage.appRuns' })
  expect(within(appRuns).getByText(/billing\.usagePage\.resetsIn/)).toBeInTheDocument()
  const names = screen
    .getAllByRole('group')
    .map((group) => group.getAttribute('aria-labelledby'))
    .map((id) => (id ? document.getElementById(id)?.textContent : null))
  expect(names.indexOf('billing.usagePage.appRuns')).toBe(
    names.indexOf('billing.usagePage.knowledgeDocuments') - 1,
  )
})

it('hides Cloud plan entitlements outside Cloud', async () => {
  const { queryClient, wrapper } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'COMMUNITY' },
  })
  queryClient.setQueryData(consoleQuery.features.vectorSpace.get.queryKey(), {
    size: 256,
    limit: 900,
    usage_unknown: false,
  })
  render(<Billing />, { wrapper })

  expect(
    await screen.findByRole('group', { name: 'billing.usagePage.triggerEvents' }),
  ).toBeInTheDocument()
  expect(
    screen.queryByRole('group', { name: 'billing.usagePage.appRequestRateLimit' }),
  ).not.toBeInTheDocument()
})

it('shows a dismissible limit dialog when the workspace receives a zero event quota', async () => {
  const key = 'trigger-events-limit-dismissed'
  const previous = localStorage.getItem(key)
  localStorage.removeItem(key)
  window.dispatchEvent(new StorageEvent('storage', { key: null, storageArea: localStorage }))
  try {
    const user = userEvent.setup()
    const { queryClient, wrapper } = createConsoleQueryWrapper({
      systemFeatures: { deployment_edition: 'CLOUD' },
      currentWorkspace: { id: 'workspace-zero-quota' },
    })
    const { wrapper: NuqsWrapper } = createNuqsTestWrapper()
    render(
      <NuqsWrapper>
        <>
          <span>Workspace</span>
          <TriggerEventsLimitPrompt />
        </>
      </NuqsWrapper>,
      { wrapper },
    )

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    await act(async () => {
      seedFeatures(queryClient, {
        billing: { subscription: { plan: 'professional' } },
        trigger_event: { limit: 0, usage: 0, reset_date: -1 },
      })
    })
    const dialog = await screen.findByRole('dialog', { name: 'billing.triggerLimitModal.title' })
    expect(within(dialog).getByTestId('billing-quota-value')).toHaveTextContent('0/0')
    await user.click(
      within(dialog).getByRole('button', { name: 'billing.triggerLimitModal.dismiss' }),
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(JSON.parse(localStorage.getItem(key)!)).toEqual({
      'workspace-zero-quota': 'professional-0-none',
    })
  } finally {
    if (previous === null) localStorage.removeItem(key)
    else localStorage.setItem(key, previous)
    window.dispatchEvent(new StorageEvent('storage', { key: null, storageArea: localStorage }))
  }
})
