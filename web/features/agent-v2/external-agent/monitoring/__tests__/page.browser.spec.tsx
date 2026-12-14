import type { ExternalMonitoringResponse } from '@dify/contracts/api/console/external-agents/types.gen'
import type { GetWorkspacesCurrentSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { page } from 'vite-plus/test/browser'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createDeferred } from '@/test/deferred'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createGifFile } from '@/test/fixtures/image-files'
import {
  agentId,
  appId,
  metrics,
  providerOverview,
  renderMonitoring,
  response,
} from './monitoring-fixture'

vi.unmock('react-i18next')

const fakeApi = setupFakeApi({
  console: {
    externalAgents: {
      byAgentId: {
        monitoring: { get: () => response() },
        tracingConfig: {
          get: () => providerOverview(),
          byProvider: {
            get: () => ({ configuration: null }),
          },
        },
      },
    },
  },
})

function api() {
  const agent = fakeApi.console.externalAgents.byAgentId
  const providers = agent.tracingConfig.byProvider
  return {
    monitoring: agent.monitoring.get,
    getOverview: agent.tracingConfig.get,
    getConfig: providers.get,
  }
}

async function mountMonitoring(
  options: {
    role?: 'owner' | 'normal'
    timezone?: string
    seedWorkspace?: boolean
  } = {},
) {
  const { queryClient, router, unmount } = await renderMonitoring(options)
  onTestFinished(async () => {
    await unmount()
    queryClient.clear()
  })
  return router
}

async function setup(
  options: {
    role?: 'owner' | 'normal'
    timezone?: string
    seedWorkspace?: boolean
  } = {},
) {
  const router = await mountMonitoring(options)
  await expect.element(page.getByRole('heading', { name: 'Monitoring', exact: true })).toBeVisible()
  return router
}

it('links directly to External Agent metrics', async () => {
  await setup()
  await expect
    .element(page.getByRole('link', { name: /^Learn more/ }))
    .toHaveAttribute(
      'href',
      'https://docs.dify.ai/en/self-host/use-dify/monitor/analysis#external-agents',
    )
})

function metric(name: RegExp) {
  return page.getByRole('article', { name })
}

beforeEach(({ onTestFinished }) => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date('2026-11-11T04:00:00Z'))
  onTestFinished(() => {
    vi.useRealTimers()
  })
})

it('shows a loading indicator until the workspace is ready', async () => {
  const workspace = createDeferred<GetWorkspacesCurrentSummaryResponse>()
  fakeApi.use({
    console: { workspaces: { current: { summary: { get: () => workspace.promise } } } },
  })
  await mountMonitoring({ seedWorkspace: false })

  const loadingLabel = agentRoster['external.api.loading']
  const indicator = page.getByRole('progressbar', { name: loadingLabel, exact: true })
  await expect.element(indicator).toBeVisible()
  await expect.element(page.getByText(loadingLabel, { exact: true })).not.toBeInTheDocument()

  workspace.resolve({
    id: TEST_WORKSPACE_ID,
    name: 'Workspace',
    role: 'owner',
    plan: null,
    credits: null,
  })
  await expect.element(page.getByRole('heading', { name: 'Monitoring', exact: true })).toBeVisible()
  await expect.element(indicator).not.toBeInTheDocument()
})

it.each([404, 410])('returns to the external roster when monitoring answers %i', async (status) => {
  api().monitoring.mockRejectedValue(apiError({ status, message: 'Agent unavailable' }))
  const router = await mountMonitoring()
  await expect.poll(() => router.replace.mock.calls).toEqual([['/agents?agent_type=external']])
  await expect
    .element(page.getByRole('heading', { name: 'Monitoring', exact: true }))
    .not.toBeInTheDocument()
})

it('keeps Today consistent with the browser calendar while requesting account-timezone App metrics across DST', async () => {
  api().monitoring.mockImplementation(async ({ query }) =>
    response(query.app_id ? metrics({ calls: 9, reported_tokens: 1800 }) : metrics()),
  )
  const calendarDate = (date: Date) =>
    `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
  const today = new Date()
  const tomorrow = new Date()
  tomorrow.setDate(today.getDate() + 1)
  // Both possible browser-calendar dates at this fixed clock are after LA's DST transition.
  const todayWindow = {
    start: `${calendarDate(today)}T08:00:00.000Z`,
    end: `${calendarDate(tomorrow)}T08:00:00.000Z`,
    timezone: 'America/Los_Angeles',
  }
  await setup()
  await expect
    .poll(() => api().monitoring.mock.calls.at(-1)?.[0])
    .toEqual({
      params: { agent_id: agentId },
      query: todayWindow,
    })
  await expect
    .element(
      metric(/^Calls$/i)
        .getByText('41', { exact: true })
        .first(),
    )
    .toBeVisible()
  await expect
    .element(
      metric(/^Reported tokens$/i)
        .getByText('8,200', { exact: true })
        .first(),
    )
    .toBeVisible()
  await page.getByRole('button', { name: /^Start date/ }).click()
  await page
    .getByRole('dialog', { name: 'Start date', exact: true })
    .getByRole('button', { name: /^1: .*November 1st, 2026/ })
    .click()
  await page.getByRole('button', { name: /^End date/ }).click()
  await page
    .getByRole('dialog', { name: 'End date', exact: true })
    .getByRole('button', { name: /^4: .*November 4th, 2026/ })
    .click()
  await page.getByRole('combobox', { name: 'Apps', exact: true }).click()
  await page.getByRole('option', { name: 'Procurement Contract Review', exact: true }).click()
  await expect
    .poll(() => api().monitoring.mock.calls.at(-1)?.[0])
    .toEqual({
      params: { agent_id: agentId },
      query: {
        start: '2026-11-01T07:00:00.000Z',
        end: '2026-11-05T08:00:00.000Z',
        timezone: 'America/Los_Angeles',
        app_id: appId,
      },
    })
  await expect
    .element(
      metric(/^Calls$/i)
        .getByText('9', { exact: true })
        .first(),
    )
    .toBeVisible()
  await expect
    .element(
      metric(/^Reported tokens$/i)
        .getByText('1,800', { exact: true })
        .first(),
    )
    .toBeVisible()
  await page.getByRole('combobox', { name: 'Time range', exact: true }).click()
  await page.getByRole('option', { name: 'Today', exact: true }).click()
  await expect
    .poll(() => api().monitoring.mock.calls.at(-1)?.[0])
    .toEqual({
      params: { agent_id: agentId },
      query: { ...todayWindow, app_id: appId },
    })
})

it('shows the current app avatars in the filter and falls back when an image is unavailable', async () => {
  const url = URL.createObjectURL(createGifFile('app.gif'))
  onTestFinished(() => URL.revokeObjectURL(url))
  api().monitoring.mockResolvedValue({
    ...response(),
    apps: [
      {
        id: appId,
        name: 'Contracts',
        type: 'workflow',
        icon_type: 'image',
        icon: 'file-id',
        icon_url: url,
      },
      {
        id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
        name: 'Support',
        type: 'advanced-chat',
        icon_type: 'emoji',
        icon: '🐙',
      },
      {
        id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
        name: 'Review',
        type: 'workflow',
        icon_type: 'image',
        icon: 'missing-file',
      },
    ],
  })
  await setup()
  await page.getByRole('combobox', { name: 'Apps' }).click()
  const contracts = page.getByRole('option', { name: 'Contracts' })
  await expect.element(contracts).toBeVisible()
  await expect.poll(() => contracts.element().querySelector('img')?.currentSrc).toBe(url)
  await expect.element(page.getByRole('option', { name: 'Support' }).getByText('🐙')).toBeVisible()
  await expect.element(page.getByRole('option', { name: 'Review' }).getByText('🔄')).toBeVisible()
})

it('keeps the Apps filter mounted during a new read and clears a removed App', async () => {
  await setup()
  const apps = page.getByRole('combobox', { name: 'Apps', exact: true })
  await apps.click()
  await page.getByRole('option', { name: 'Procurement Contract Review', exact: true }).click()
  await expect.poll(() => api().monitoring.mock.calls.at(-1)?.[0].query.app_id).toBe(appId)
  await expect.element(metric(/^Calls$/i)).toBeVisible()

  const next = createDeferred<ExternalMonitoringResponse>()
  api().monitoring.mockImplementationOnce(() => next.promise)
  await page.getByRole('combobox', { name: 'Time range', exact: true }).click()
  await page.getByRole('option', { name: 'Last 30 days', exact: true }).click()
  await expect.element(apps).toHaveTextContent('Procurement Contract Review')

  next.resolve({ ...response(), apps: [] })
  await expect.element(apps).toHaveTextContent('All apps')
  await expect.poll(() => api().monitoring.mock.calls.at(-1)?.[0].query.app_id).toBeUndefined()
})

it('shows Normal aggregate data without App or provider access and distinguishes unknown, zero and an empty period', async () => {
  api()
    .monitoring.mockResolvedValueOnce(
      response(
        metrics({
          calls: 2,
          reported_tokens: 0,
          average_call_duration: null,
          token_reporting_coverage: 0,
          token_reporting_numerator: 0,
          token_reporting_denominator: 2,
        }),
        false,
      ),
    )
    .mockResolvedValue(
      response(
        metrics({
          calls: 0,
          reported_tokens: null,
          average_call_duration: null,
          token_reporting_coverage: null,
          token_reporting_numerator: 0,
          token_reporting_denominator: 0,
        }),
        false,
      ),
    )
  await setup({ role: 'normal', timezone: 'UTC' })
  await expect
    .element(
      metric(/^Reported tokens$/i)
        .getByText('0', { exact: true })
        .first(),
    )
    .toBeVisible()
  await expect
    .element(
      metric(/^Average call duration$/i)
        .getByText('—', { exact: true })
        .first(),
    )
    .toBeVisible()
  await expect
    .element(
      metric(/^Token reporting coverage$/i)
        .getByText('0%', { exact: true })
        .first(),
    )
    .toBeVisible()
  await expect
    .element(page.getByRole('combobox', { name: 'Apps', exact: true }))
    .not.toBeInTheDocument()
  await expect
    .element(page.getByRole('button', { name: /Tracing app performance/ }))
    .not.toBeInTheDocument()
  expect(api().getConfig).not.toHaveBeenCalled()
  expect(api().getOverview).not.toHaveBeenCalled()
  await page.getByRole('combobox', { name: 'Time range', exact: true }).click()
  await page.getByRole('option', { name: 'Last 7 days', exact: true }).click()
  await expect.element(metric(/^Calls$/i).getByText('0', { exact: true })).toBeVisible()
  for (const card of [
    metric(/^Reported tokens$/i),
    metric(/^Average call duration$/i),
    metric(/^Token reporting coverage$/i),
  ]) {
    await expect.element(card.getByText('—', { exact: true })).toBeVisible()
  }
  for (const title of [
    /^Calls$/i,
    /^Reported tokens$/i,
    /^Average call duration$/i,
    /^Token reporting coverage$/i,
  ]) {
    await expect
      .element(metric(title).getByText('No calls in this period.', { exact: true }))
      .toBeVisible()
  }
  expect(api().monitoring.mock.calls.at(-1)?.[0].query).not.toHaveProperty('app_id')
  expect(api().getConfig).not.toHaveBeenCalled()
  expect(api().getOverview).not.toHaveBeenCalled()
  const failedRequest = createDeferred<ExternalMonitoringResponse>()
  api().monitoring.mockImplementationOnce(() => failedRequest.promise)
  await page.getByRole('combobox', { name: 'Time range', exact: true }).click()
  await page.getByRole('option', { name: 'Last 30 days', exact: true }).click()
  await expect
    .element(metric(/^Calls$/i).getByText('No calls in this period.', { exact: true }))
    .toBeVisible()
  failedRequest.reject(apiError({ status: 503, message: 'Service unavailable' }))
  await expect
    .element(page.getByRole('progressbar', { name: 'Loading', exact: true }).first())
    .not.toBeInTheDocument()
  const retry = page.getByRole('button', { name: 'Retry', exact: true })
  await expect.element(retry).toBeVisible()
  await expect.element(page.getByRole('alert').getByText('Something went wrong')).toBeVisible()
  await expect.element(metric(/^Calls$/i)).not.toBeInTheDocument()
  await retry.click()
  await expect
    .element(metric(/^Calls$/i).getByText('No calls in this period.', { exact: true }))
    .toBeVisible()
})
