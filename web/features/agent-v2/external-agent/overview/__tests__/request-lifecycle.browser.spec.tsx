import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import app from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import { consoleQuery } from '@/service/console'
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
    externalAgents: {
      capabilities: { get: () => createExternalAgentCapabilities() },
      byAgentId: { get: () => detail, references: { get: () => createExternalAgentReferences() } },
    },
    externalAgentTests: { leavePage: { post: () => ({ result: 'success' }) } },
  },
})

it('keeps the loaded overview and its page session after a background detail read fails', async ({
  onTestFinished,
}) => {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    keySeparator: false,
    resources: { 'en-US': { agentRoster, app, common } },
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper({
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
  onTestFinished(async () => {
    await rendered.unmount()
    queryClient.clear()
  })
  const heading = page.getByRole('heading', { name: detail.asset.name })
  await expect.element(heading).toBeVisible()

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
  await rendered.unmount()
  await vi.waitFor(() =>
    expect(api.console.externalAgentTests.leavePage.post).toHaveBeenCalledOnce(),
  )
})
