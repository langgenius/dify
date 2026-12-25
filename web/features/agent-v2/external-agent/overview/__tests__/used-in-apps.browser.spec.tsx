import type { ExternalAgentAppReferenceResponse } from '@dify/contracts/api/console/external-agents/types.gen'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import app from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import { consoleQuery } from '@/service/console'
import { createExternalAgentReferences } from '@/test/console/external-agents'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createGifFile } from '@/test/fixtures/image-files'
import { render } from '@/test/render-with-router'
import { ExternalAgentUsedInApps } from '../used-in-apps'

vi.unmock('react-i18next')

const api = setupFakeApi({
  console: {
    externalAgents: {
      byAgentId: { references: { get: () => createExternalAgentReferences() } },
    },
  },
})
const references = () => api.console.externalAgents.byAgentId.references.get

const agentId = '22222222-2222-4222-8222-222222222222'
const appReference = (
  overrides: Partial<ExternalAgentAppReferenceResponse> = {},
): ExternalAgentAppReferenceResponse => ({
  app_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
  name: 'Approvals',
  status: 'normal',
  mode: 'workflow',
  node_ids: ['external'],
  icon_type: null,
  icon: null,
  icon_background: null,
  icon_url: null,
  ...overrides,
})

async function mountUsedInApps() {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    keySeparator: false,
    resources: { 'en-US': { agentRoster, app, common } },
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper()
  onTestFinished(() => queryClient.clear())
  await render(
    <QueryProvider>
      <I18nextProvider i18n={i18n}>
        <ExternalAgentUsedInApps agentId={agentId} />
      </I18nextProvider>
    </QueryProvider>,
  )
  return queryClient
}

async function setup() {
  const queryClient = await mountUsedInApps()
  await expect.element(page.getByRole('link', { name: /Approvals/ })).toBeVisible()
  return queryClient
}

it('retries a failed first read and shows the newly loaded app', async () => {
  references()
    .mockRejectedValueOnce(apiError({ status: 503, message: 'Service unavailable' }))
    .mockResolvedValue(createExternalAgentReferences({ apps: [appReference()] }))
  await mountUsedInApps()

  const alert = page.getByText('Something went wrong', { exact: true })
  await expect.element(alert).toBeVisible()
  await page.getByRole('button', { name: 'Retry', exact: true }).click()

  await expect.element(page.getByRole('link', { name: /Approvals/ })).toBeVisible()
  await expect.element(alert).not.toBeInTheDocument()
  expect(references()).toHaveBeenCalledTimes(2)
})

// spec: agent-v2-access/count-direct-agent-app-callers-once
it('opens an Agent App caller by its Agent ID and keeps existing Workflow links', async () => {
  const parent = '33333333-3333-4333-8333-333333333333'
  references().mockResolvedValue(
    createExternalAgentReferences({
      apps: [
        appReference(),
        appReference({
          agent_id: parent,
          app_id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
          mode: 'agent',
          node_ids: [],
          name: 'Billing Agent',
        }),
      ],
    }),
  )
  await setup()

  await expect.element(page.getByRole('heading', { name: /Used in apps.*2/ })).toBeVisible()
  await expect
    .element(page.getByRole('link', { name: /Billing Agent/ }))
    .toHaveAttribute('href', `/agents/${parent}/configure`)
  await expect
    .element(page.getByRole('link', { name: /Approvals/ }))
    .toHaveAttribute('href', '/app/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/workflow')
})

it('uses the referenced App emoji and background instead of its workflow mode icon', async () => {
  references().mockResolvedValue(
    createExternalAgentReferences({
      apps: [appReference({ icon_type: 'emoji', icon: '🐙', icon_background: '#E4FBCC' })],
    }),
  )
  await setup()
  const link = page.getByRole('link', { name: /Approvals/ })
  const emoji = link.getByText('🐙', { exact: true })
  await expect.element(emoji).toBeVisible()
  expect(getComputedStyle(emoji.element()).backgroundColor).toBe('rgb(228, 251, 204)')
  await expect.element(link.getByText('🔄', { exact: true })).not.toBeInTheDocument()
  expect(references()).toHaveBeenCalledExactlyOnceWith({ params: { agent_id: agentId } })
})

it('loads the display URL and replaces it with the latest App icon after a references refetch', async () => {
  const firstUrl = URL.createObjectURL(createGifFile('first.gif'))
  const secondUrl = URL.createObjectURL(createGifFile('updated.gif'))
  onTestFinished(() => {
    URL.revokeObjectURL(firstUrl)
    URL.revokeObjectURL(secondUrl)
  })
  const reference = appReference({
    icon_type: 'image',
    icon: 'opaque-upload-id',
    icon_url: firstUrl,
  })
  references().mockResolvedValue(createExternalAgentReferences({ apps: [reference] }))
  const queryClient = await setup()
  const link = page.getByRole('link', { name: /Approvals/ })
  await expect.poll(() => link.element().querySelector('img')?.naturalWidth).toBe(1)
  expect(link.element().querySelector('img')?.currentSrc).toBe(firstUrl)

  references().mockResolvedValue(
    createExternalAgentReferences({ apps: [{ ...reference, icon_url: secondUrl }] }),
  )
  await queryClient.refetchQueries({
    queryKey: consoleQuery.externalAgents.byAgentId.references.get.queryOptions({
      input: { params: { agent_id: agentId } },
    }).queryKey,
  })
  await expect.poll(() => link.element().querySelector('img')?.currentSrc).toBe(secondUrl)
  await expect.poll(() => link.element().querySelector('img')?.naturalWidth).toBe(1)
  expect(references()).toHaveBeenCalledTimes(2)
})

it('keeps readable fallbacks when icon metadata or an uploaded image URL is unavailable', async () => {
  references().mockResolvedValue(
    createExternalAgentReferences({
      apps: [
        appReference(),
        appReference({
          app_id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
          name: 'Support',
          mode: 'advanced-chat',
          icon_type: 'image',
          icon: 'opaque-upload-id',
        }),
      ],
    }),
  )
  await setup()
  await expect
    .element(page.getByRole('link', { name: /Approvals/ }).getByText('🔄', { exact: true }))
    .toBeVisible()
  const support = page.getByRole('link', { name: /Support/ })
  await expect.element(support.getByText('💬', { exact: true })).toBeVisible()
  expect(support.element().querySelector('img')).toBeNull()
  expect(references()).toHaveBeenCalledTimes(1)
})
