import { createInstance } from 'i18next'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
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
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import {
  createExternalOperation,
  createExternalVerification,
} from '../../../roster/__tests__/external-connection-fixture'
import { ExternalAgentOverviewPage } from '../page'

vi.unmock('react-i18next')

let detail: ReturnType<typeof createExternalAgentDetail>
const api = setupFakeApi({
  console: {
    externalAgents: {
      capabilities: { get: () => createExternalAgentCapabilities() },
      verify: { post: () => createExternalVerification() },
      byAgentId: {
        get: () => detail,
        connection: { put: () => createExternalOperation({ kind: 'update_connection' }) },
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
    verify: agents.verify.post,
    saveConnection: agent.connection.put,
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
            <AppToaster timeout={0} />
          </I18nextProvider>
        </NuqsTestingAdapter>
      </NavigationProvider>
    </QueryProvider>,
  )
  const leavePage = api.console.externalAgentTests.leavePage.post
  onTestFinished(async () => {
    toast.dismiss()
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

async function checkForAgentCardUpdates() {
  const refresh = page.getByRole('button', { name: 'Check for updates', exact: true })
  await refresh.click()
  return refresh
}

function notification(name: string) {
  return page.getByRole('region', { name: 'Notifications' }).getByRole('dialog', { name })
}

it('refreshes the visible skills using the saved Bearer connection', async () => {
  const { verify, saveConnection } = requests()
  const { endpoint, revision_id: revisionId } = detail.connection
  const agentId = detail.asset.id
  const proof = createExternalVerification({
    warnings: { technical: [], business: ['skills_changed'] },
  })
  const result = hold(verify)
  const saving = hold(saveConnection)
  const { unmountSession } = await setup()

  await page.getByRole('button', { name: 'Manage agent', exact: true }).click()
  const menu = page.getByRole('menu')
  await expect.element(menu).toBeVisible()
  await expect
    .element(menu.getByRole('menuitem', { name: 'Check for updates', exact: true }))
    .not.toBeInTheDocument()
  await userEvent.keyboard('{Escape}')
  await expect.element(menu).not.toBeInTheDocument()
  const refresh = await checkForAgentCardUpdates()

  await expect.element(refresh).toBeDisabled()
  expect(await result.arrived).toEqual({
    body: {
      endpoint,
      auth_type: 'bearer',
      credential_action: 'keep',
      agent_id: agentId,
      expected_connection_revision_id: revisionId,
    },
  })
  expect(saveConnection).not.toHaveBeenCalled()
  result.resolve(proof)

  expect(await saving.arrived).toEqual({
    params: { agent_id: agentId },
    body: {
      verification_id: proof.verification_id,
      expected_revision_id: revisionId,
      idempotency_key: expect.any(String),
    },
  })
  await expect.element(refresh).toBeDisabled()

  const updatedRevisionId = '77777777-7777-4777-8777-777777777777'
  detail = {
    ...detail,
    asset: { ...detail.asset, active_connection_revision_id: updatedRevisionId },
    connection: {
      ...detail.connection,
      revision_id: updatedRevisionId,
      card: {
        ...detail.connection.card,
        skills: [{ id: 'renewal-review', name: 'Renewal review' }],
      },
    },
  }
  saving.release()

  const updated = notification('Agent Card updated.')
  await expect.element(updated.getByText('Agent skills have changed.')).toBeVisible()
  await expect.element(page.getByRole('heading', { name: 'Renewal review' })).toBeVisible()
  await expect
    .element(page.getByRole('heading', { name: 'Contract review' }))
    .not.toBeInTheDocument()
  await expect.element(refresh).toBeEnabled()
  await unmountSession()
})

it('saves a card with only an identity change and shows a title without change details', async () => {
  const proof = createExternalVerification({
    warnings: { business: ['agent_info_changed'], technical: [] },
  })
  requests().verify.mockResolvedValueOnce(proof)
  const { unmountSession } = await setup()

  await checkForAgentCardUpdates()
  await expect.element(notification('Agent Card updated.')).toHaveTextContent('Agent Card updated.')
  expect(requests().saveConnection).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: detail.asset.id },
    body: {
      verification_id: proof.verification_id,
      expected_revision_id: detail.connection.revision_id,
      idempotency_key: expect.any(String),
    },
  })
  await unmountSession()
})

it('reports an up-to-date card from the save result for a connection without authentication', async () => {
  detail.connection = { ...detail.connection, auth_type: 'none', has_credential: false }
  requests().saveConnection.mockResolvedValueOnce(
    createExternalOperation({ kind: 'update_connection', result: { changed: false } }),
  )
  const { unmountSession } = await setup()

  await checkForAgentCardUpdates()
  await expect.element(notification('Agent Card is already up to date.')).toBeVisible()
  expect(requests().verify).toHaveBeenCalledExactlyOnceWith({
    body: {
      endpoint: detail.connection.endpoint,
      auth_type: 'none',
      credential_action: 'remove',
      agent_id: detail.asset.id,
      expected_connection_revision_id: detail.connection.revision_id,
    },
  })
  expect(requests().saveConnection).toHaveBeenCalledOnce()
  await unmountSession()
})

it('shows the actionable verification failure without saving the connection', async () => {
  requests().verify.mockRejectedValueOnce(
    apiError({
      code: 'verification_failed',
      status: 400,
      message: 'Could not verify the connection.',
      details: {
        details: { reason: 'authentication_failed', subreason: 'token_invalid_or_expired' },
      },
    }),
  )
  const { unmountSession } = await setup()

  const refresh = await checkForAgentCardUpdates()
  await expect.element(notification('The Bearer token is invalid or has expired.')).toBeVisible()
  await expect.element(refresh).toBeEnabled()
  expect(requests().saveConnection).not.toHaveBeenCalled()
  await unmountSession()
})

it('shows both Agent Card field diagnostics in the failure toast without saving', async () => {
  requests().verify.mockRejectedValueOnce(
    apiError({
      code: 'verification_failed',
      status: 400,
      message: 'Could not verify the connection.',
      details: {
        details: {
          reason: 'invalid_agent_card',
          subreason: 'agent_card_field_invalid',
          card_errors: [
            { path: 'skills[0].description', code: 'missing' },
            { path: 'supportedInterfaces[0].url', code: 'invalid' },
          ],
        },
      },
    }),
  )
  const { unmountSession } = await setup()

  const refresh = await checkForAgentCardUpdates()
  const notifications = page.getByRole('region', { name: 'Notifications' })
  const failure = notifications.getByRole('dialog', {
    name: 'Could not verify the Agent Card.',
    exact: true,
  })
  await expect.element(failure).toBeVisible()
  await expect
    .element(failure.getByText('skills[0].description is required.', { exact: true }))
    .toBeVisible()
  await expect
    .element(failure.getByText('supportedInterfaces[0].url is invalid.', { exact: true }))
    .toBeVisible()
  await expect.element(refresh).toBeEnabled()
  expect(notifications.getByRole('dialog').all()).toHaveLength(1)
  expect(requests().saveConnection).not.toHaveBeenCalled()
  await unmountSession()
})

it('requires approval for technical changes and shows each saved change on its own row', async () => {
  const proof = createExternalVerification({
    capabilities: { streaming: false, traceability_supported: true },
    warnings: {
      business: ['agent_info_changed', 'skills_changed'],
      technical: ['input_modes_narrowed', 'streaming_removed'],
    },
  })
  requests().verify.mockResolvedValueOnce(proof).mockResolvedValueOnce(proof)
  const { unmountSession } = await setup()
  const review = page.getByRole('dialog', { name: 'Agent Card updates', exact: true })

  const refresh = await checkForAgentCardUpdates()
  await expect.element(review.getByText('What changes if you save')).toBeVisible()
  await expect.element(review.getByText(/Streaming is no longer supported/)).toBeVisible()
  await expect
    .element(review)
    .not.toMatchTextContent(/service information has changed|agent_info_changed/i)
  expect(requests().saveConnection).not.toHaveBeenCalled()
  await review.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect.element(review).not.toBeInTheDocument()
  await expect.element(refresh).toHaveFocus()
  expect(requests().saveConnection).not.toHaveBeenCalled()

  await refresh.click()
  await review.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect.element(review).not.toBeInTheDocument()
  const updated = notification('Agent Card updated.')
  const skills = updated.getByText('Agent skills have changed.', { exact: true })
  const inputFormats = updated.getByText('Supported input formats have been narrowed.', {
    exact: true,
  })
  const streaming = updated.getByText('Streaming is no longer supported.', { exact: true })
  await expect.element(skills).toBeVisible()
  await expect.element(inputFormats).toBeVisible()
  await expect.element(streaming).toBeVisible()
  await expect
    .element(updated)
    .not.toMatchTextContent(/service information has changed|agent_info_changed/i)
  expect(inputFormats.element().getBoundingClientRect().top).toBeGreaterThanOrEqual(
    skills.element().getBoundingClientRect().bottom,
  )
  expect(streaming.element().getBoundingClientRect().top).toBeGreaterThanOrEqual(
    inputFormats.element().getBoundingClientRect().bottom,
  )
  expect(requests().saveConnection).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: detail.asset.id },
    body: {
      verification_id: proof.verification_id,
      expected_revision_id: detail.connection.revision_id,
      idempotency_key: expect.any(String),
    },
  })
  await unmountSession()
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
