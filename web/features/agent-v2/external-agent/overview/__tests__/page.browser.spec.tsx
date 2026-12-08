import { createInstance } from 'i18next'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import app from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import {
  createExternalAgentCapabilities,
  createExternalAgentDetail,
  createExternalAgentReferences,
} from '@/test/console/external-agents'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import { ExternalAgentOverviewPage } from '../page'

vi.unmock('react-i18next')

let detail: ReturnType<typeof createExternalAgentDetail>
const api = setupFakeApi({
  console: {
    externalAgents: {
      capabilities: { get: () => createExternalAgentCapabilities() },
      byAgentId: {
        get: () => detail,
        references: {
          get: () =>
            createExternalAgentReferences({
              apps: [
                {
                  app_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
                  name: 'Approvals',
                  mode: 'workflow',
                  node_ids: ['external'],
                  icon_type: null,
                  icon: null,
                  icon_background: null,
                  icon_url: null,
                },
              ],
            }),
        },
        tracing: {
          put: ({ body }) => {
            detail = { ...detail, asset: { ...detail.asset, tracing_enabled: body.enabled } }
            return detail.asset
          },
        },
        delete: () => undefined,
      },
    },
    workspaces: { current: { members: { get: () => ({ accounts: [] }) } } },
    externalAgentTests: { leavePage: { post: () => ({ result: 'success' }) } },
  },
})

function requests() {
  const agents = api.console.externalAgents
  const agent = agents.byAgentId
  return {
    detail: agent.get,
    references: agent.references.get,
    capabilities: agents.capabilities.get,
    tracing: agent.tracing.put,
    remove: agent.delete,
  }
}

async function setup(role: 'owner' | 'normal' = 'owner') {
  await page.viewport(1512, 982)
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    keySeparator: false,
    resources: { 'en-US': { agentRoster, app, common } },
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper({
    currentWorkspace: { role, id: detail.asset.tenant_id },
  })
  const { NavigationProvider, router } = createTestNavigation({
    url: `/external-agent/${detail.asset.id}/overview`,
  })
  const view = await render(
    <QueryProvider>
      <NavigationProvider>
        <NuqsTestingAdapter hasMemory>
          <I18nextProvider i18n={i18n}>
            <div className="flex h-screen min-w-0 flex-col">
              <ExternalAgentOverviewPage agentId={detail.asset.id} />
            </div>
          </I18nextProvider>
        </NuqsTestingAdapter>
      </NavigationProvider>
    </QueryProvider>,
  )
  const leavePage = api.console.externalAgentTests.leavePage.post
  onTestFinished(async () => {
    await view.unmount()
    queryClient.clear()
  })
  return {
    router,
    async unmountSession() {
      await view.unmount()
      await vi.waitFor(() => expect(leavePage).toHaveBeenCalledOnce())
    },
  }
}

beforeEach(() => {
  detail = createExternalAgentDetail()
  detail.asset.name = 'Live Reviewer'
})

it('explains why app creation is disabled on hover and keyboard focus', async () => {
  detail.asset.enabled = false
  const { unmountSession } = await setup()

  const createApp = page.getByRole('button', { name: 'Create app', exact: true })
  const tooltip = page.getByRole('tooltip')
  const reason = 'This agent is disabled. Enable it to create an app.'
  await createApp.hover()
  await expect.element(tooltip).toHaveTextContent(reason)
  await expect.element(createApp).toHaveAttribute('aria-disabled', 'true')

  await page.getByRole('heading', { name: 'Live Reviewer', exact: true }).hover()
  await expect.element(tooltip).not.toBeInTheDocument()
  page.getByRole('button', { name: 'Test agent', exact: true }).element().focus()
  await userEvent.tab()
  await expect.element(createApp).toHaveFocus()
  await expect.element(createApp).toHaveAccessibleDescription(reason)
  await expect.element(tooltip).toBeVisible()
  await userEvent.keyboard('{Enter}')
  await expect.element(page.getByRole('menu')).not.toBeInTheDocument()
  await unmountSession()
})

it('offers workflow and chatflow creation when the agent is enabled', async () => {
  const { unmountSession } = await setup()
  await page.getByRole('button', { name: 'Create app', exact: true }).click()

  const menu = page.getByRole('menu')
  await expect
    .element(menu.getByRole('menuitem', { name: app['types.workflow'], exact: true }))
    .toHaveAttribute('href', '/apps?create=blank&mode=workflow')
  await expect
    .element(menu.getByRole('menuitem', { name: app['types.advanced'], exact: true }))
    .toHaveAttribute('href', '/apps?create=blank&mode=advanced-chat')
  await unmountSession()
})

it('switches from the overview loading indicator to the app references loading state', async () => {
  const detailResponse = createDeferred<ReturnType<typeof createExternalAgentDetail>>()
  const referencesResponse = createDeferred<ReturnType<typeof createExternalAgentReferences>>()
  requests().detail.mockReturnValue(detailResponse.promise)
  requests().references.mockReturnValue(referencesResponse.promise)
  const { unmountSession } = await setup()

  const indicator = page.getByRole('progressbar', { name: common.loading })
  const referencesStatus = page.getByRole('status')
  const loadingText = page.getByText(agentRoster['external.api.loading'], { exact: true })
  await expect.element(indicator).toBeVisible()
  await expect.element(loadingText).not.toBeInTheDocument()

  detailResponse.resolve(detail)
  await expect.element(page.getByRole('heading', { name: 'Live Reviewer' })).toBeVisible()
  await expect.element(indicator).not.toBeInTheDocument()
  await expect.element(referencesStatus).toHaveTextContent(common.loading)
  await expect.element(loadingText).not.toBeInTheDocument()

  referencesResponse.resolve(createExternalAgentReferences())
  await expect.element(page.getByText(agentRoster['external.overview.emptyApps'])).toBeVisible()
  await expect.element(referencesStatus).not.toBeInTheDocument()
  await unmountSession()
})

it('offers both connection and tracing documentation on the overview', async () => {
  const { unmountSession } = await setup()

  const connection = page.getByRole('link', { name: 'View Docs', exact: true })
  await expect.element(connection).toBeVisible()
  await expect.element(connection).toHaveAttribute('target', '_blank')
  await expect
    .element(connection)
    .toHaveAttribute(
      'href',
      'https://docs.dify.ai/en/self-host/use-dify/build/new-agent/external-agents#connect',
    )
  await userEvent.keyboard('{Tab}')
  connection.element().focus()
  await expect.element(connection).toHaveFocus()
  await expect.element(page.getByText('View Docs', { exact: true })).toBeVisible()

  await page.getByRole('button', { name: 'Tracing', exact: true }).click()
  const tracingHelp = page.getByRole('dialog', { name: 'Tracing', exact: true })
  await expect.element(tracingHelp).toMatchTextContent(agentRoster['external.overview.tracingHint'])
  await expect
    .element(tracingHelp.getByRole('link', { name: /^Learn more/ }))
    .toHaveAttribute(
      'href',
      'https://docs.dify.ai/en/self-host/use-dify/build/new-agent/external-agents#internal-tracing',
    )
  await unmountSession()
})

it('renders saved asset and service declarations and waits for the server before changing tracing', async () => {
  const { unmountSession } = await setup()
  await expect
    .element(page.getByRole('heading', { name: 'Live Reviewer', exact: true }))
    .toBeVisible()
  await expect.element(page.getByText('Example Agent Services', { exact: true })).toBeVisible()
  await expect
    .element(page.getByRole('link', { name: /Approvals/ }))
    .toHaveAttribute('href', '/app/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/overview')
  await expect
    .element(page.getByRole('link', { name: /^View documentation\b/ }))
    .toHaveAttribute('href', 'https://agents.example.test/docs')
  const example = page.getByText(
    'Review this contract and identify clauses that may expose us to risk.',
    { exact: true },
  )
  await page.getByRole('button', { name: 'Example requests', exact: true }).first().click()
  await expect.element(example).toBeVisible()
  const waiting = createDeferred<ReturnType<typeof createExternalAgentDetail>['asset']>()
  requests().tracing.mockImplementation(async ({ body }) => {
    await waiting.promise
    detail = { ...detail, asset: { ...detail.asset, tracing_enabled: body.enabled } }
    return detail.asset
  })
  const tracing = page.getByRole('switch', { name: 'Tracing', exact: true })
  await expect.element(tracing).toBeChecked()
  await tracing.click()
  await expect.element(tracing).toBeDisabled()
  await expect.element(tracing).toBeChecked()
  waiting.resolve({ ...detail.asset, tracing_enabled: false })
  await expect.element(tracing).not.toBeChecked()
  await expect.element(tracing).toBeEnabled()
  expect(requests().tracing.mock.lastCall?.[0]).toEqual({
    params: { agent_id: detail.asset.id },
    body: { enabled: false },
  })
  await unmountSession()
})

it.each([404, 410])('returns to the external roster when the agent answers %i', async (status) => {
  requests().detail.mockRejectedValue(apiError({ status, message: 'Agent unavailable' }))
  const { router } = await setup()
  await expect.poll(() => router.replace.mock.calls).toEqual([['/agents?agent_type=external']])
  await expect
    .element(page.getByRole('heading', { name: 'Contract Review Agent', exact: true }))
    .not.toBeInTheDocument()
  expect(requests().references).not.toHaveBeenCalled()
})

it('returns to the external roster as soon as the current agent is deleted', async () => {
  const { router } = await setup()
  await expect.element(page.getByRole('heading', { name: 'Live Reviewer' })).toBeVisible()
  const detailRequests = requests().detail.mock.calls.length
  requests().detail.mockRejectedValue(apiError({ status: 404, message: 'Not found' }))

  await page.getByRole('button', { name: 'Manage agent', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Delete agent', exact: true }).click()
  const dialog = page.getByRole('alertdialog', { name: 'Delete agent?', exact: true })
  await expect.element(dialog.getByRole('button', { name: 'Delete agent' })).toBeEnabled()
  const referenceRequests = requests().references.mock.calls.length
  requests().references.mockRejectedValue(apiError({ status: 404, message: 'Not found' }))
  await dialog.getByRole('button', { name: 'Delete agent' }).click()

  await expect.poll(() => router.replace.mock.calls).toEqual([['/agents?agent_type=external']])
  expect(requests().remove).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: detail.asset.id },
  })
  await expect.element(dialog).not.toBeInTheDocument()
  expect(requests().detail).toHaveBeenCalledTimes(detailRequests)
  expect(requests().references).toHaveBeenCalledTimes(referenceRequests)
})

it('keeps detail, references and test requests unavailable for the aggregate-only role', async () => {
  const { router } = await setup('normal')
  await expect
    .element(page.getByRole('alert'))
    .toHaveTextContent('You do not have access to this external agent.')
  expect(requests().detail).not.toHaveBeenCalled()
  expect(requests().references).not.toHaveBeenCalled()
  expect(requests().capabilities).not.toHaveBeenCalled()
  expect(api.console.externalAgentTests.leavePage.post).not.toHaveBeenCalled()
  expect(router.replace).not.toHaveBeenCalled()
})
