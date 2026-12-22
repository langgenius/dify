import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import app from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import {
  createExternalAgentCapabilities,
  createExternalAgentDetail,
  createExternalAgentReferences,
} from '@/test/console/external-agents'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import { ExternalAgentOverviewPage } from '../page'

vi.unmock('react-i18next')

const detail = createExternalAgentDetail()
const api = setupFakeApi({
  console: {
    workspaces: { current: { members: { get: () => ({ accounts: [] }) } } },
    externalAgents: {
      capabilities: { get: () => createExternalAgentCapabilities() },
      byAgentId: { get: () => detail, references: { get: () => createExternalAgentReferences() } },
    },
    externalAgentTests: { leavePage: { post: () => ({ result: 'success' }) } },
  },
})

async function renderOverview() {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    keySeparator: false,
    resources: { 'en-US': { agentRoster, app, common } },
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper({
    accountProfile: { timezone: 'Pacific/Auckland' },
    currentWorkspace: { role: 'owner', id: detail.asset.tenant_id },
  })
  const { NavigationProvider } = createTestNavigation({ url: '/agents' })
  const rendered = await render(
    <QueryProvider>
      <NavigationProvider>
        <I18nextProvider i18n={i18n}>
          <ExternalAgentOverviewPage agentId={detail.asset.id} />
        </I18nextProvider>
      </NavigationProvider>
    </QueryProvider>,
  )
  return {
    queryClient,
    async unmount() {
      await rendered.unmount()
      queryClient.clear()
    },
  }
}

it('keeps the loaded overview and its page session after a background detail read fails', async () => {
  const { queryClient, unmount } = await renderOverview()
  onTestFinished(unmount)
  const heading = page.getByRole('heading', { name: detail.asset.name })
  await expect.element(heading).toBeVisible()
  await expect
    .element(page.getByText('Verified Nov 2, 2026', { exact: true }))
    .toHaveAttribute('datetime', '2026-11-01T12:00:00.000Z')

  const backend = api.console.externalAgents.byAgentId.get
  backend.mockImplementationOnce(() => {
    throw apiError({ status: 503, message: 'Service unavailable' })
  })
  await queryClient.refetchQueries({
    queryKey: consoleQuery.externalAgents.byAgentId.get.key({
      input: { params: { agent_id: detail.asset.id } },
    }),
  })

  expect(backend).toHaveBeenCalledTimes(2)
  await expect.element(heading).toBeVisible()
  expect(api.console.externalAgentTests.leavePage.post).not.toHaveBeenCalled()
  await unmount()
  await vi.waitFor(() =>
    expect(api.console.externalAgentTests.leavePage.post).toHaveBeenCalledOnce(),
  )
})

it('clears the cached overview and ends its page session on a definitive access denial', async () => {
  const { queryClient, unmount } = await renderOverview()
  onTestFinished(unmount)
  const heading = page.getByRole('heading', { name: detail.asset.name })
  await expect.element(heading).toBeVisible()

  api.console.externalAgents.byAgentId.get.mockRejectedValueOnce(
    apiError({ status: 403, message: 'Access denied' }),
  )
  await queryClient.refetchQueries({
    queryKey: consoleQuery.externalAgents.byAgentId.get.key({
      input: { params: { agent_id: detail.asset.id } },
    }),
  })

  await expect
    .element(page.getByRole('alert'))
    .toHaveTextContent('You do not have access to this external agent.')
  await expect.element(heading).not.toBeInTheDocument()
  await vi.waitFor(() =>
    expect(api.console.externalAgentTests.leavePage.post).toHaveBeenCalledOnce(),
  )
})

it('can retry a first-load detail failure', async () => {
  const backend = api.console.externalAgents.byAgentId.get
  backend.mockImplementationOnce(() => {
    throw apiError({ status: 503, message: 'Service unavailable' })
  })
  const { unmount } = await renderOverview()
  onTestFinished(unmount)

  await expect.element(page.getByRole('alert').getByText('Something went wrong')).toBeVisible()
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect.element(page.getByRole('heading', { name: detail.asset.name })).toBeVisible()
  expect(backend).toHaveBeenCalledTimes(2)
  await unmount()
  await vi.waitFor(() =>
    expect(api.console.externalAgentTests.leavePage.post).toHaveBeenCalledOnce(),
  )
})

it('reuses fresh overview data when editing and preserves a draft across a background refresh', async () => {
  const { queryClient, unmount } = await renderOverview()
  onTestFinished(unmount)
  const backend = api.console.externalAgents.byAgentId.get
  const edit = page.getByRole('button', { name: 'Edit connection' })
  const dialog = page.getByRole('dialog', { name: 'Edit connection' })
  const endpoint = dialog.getByRole('textbox', { name: 'A2A endpoint' })
  await edit.click()
  await expect.element(endpoint).toHaveValue(detail.connection.endpoint)
  expect(backend).toHaveBeenCalledOnce()

  await endpoint.fill('https://draft.example.test/agent')
  const latest = 'https://latest.example.test/agent'
  backend.mockResolvedValueOnce({
    ...detail,
    connection: { ...detail.connection, endpoint: latest },
  })
  await queryClient.refetchQueries({ queryKey: consoleQuery.externalAgents.byAgentId.get.key() })
  await expect.element(endpoint).toHaveValue('https://draft.example.test/agent')
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  await edit.click()
  await expect.element(endpoint).toHaveValue(latest)
  expect(backend).toHaveBeenCalledTimes(2)
  await unmount()
  await vi.waitFor(() =>
    expect(api.console.externalAgentTests.leavePage.post).toHaveBeenCalledOnce(),
  )
})

it('can retry loading stale settings from the Edit connection dialog', async () => {
  const backend = api.console.externalAgents.byAgentId.get
  const { queryClient, unmount } = await renderOverview()
  onTestFinished(unmount)
  const edit = page.getByRole('button', { name: 'Edit connection' })
  await expect.element(edit).toBeVisible()
  await invalidateQueryKeys(queryClient, [consoleQuery.externalAgents.byAgentId.get.key()], {
    refetchType: 'none',
  })
  backend.mockImplementationOnce(() => {
    throw apiError({ status: 503, message: 'Service unavailable' })
  })

  await edit.click()
  const dialog = page.getByRole('dialog', { name: 'Edit connection' })
  const retry = dialog.getByRole('button', { name: 'Retry' })
  await expect.element(retry).toBeVisible()
  await retry.click()

  await expect
    .element(dialog.getByRole('textbox', { name: 'A2A endpoint' }))
    .toHaveValue(detail.connection.endpoint)
  expect(backend).toHaveBeenCalledTimes(3)
  await unmount()
  await vi.waitFor(() =>
    expect(api.console.externalAgentTests.leavePage.post).toHaveBeenCalledOnce(),
  )
})
