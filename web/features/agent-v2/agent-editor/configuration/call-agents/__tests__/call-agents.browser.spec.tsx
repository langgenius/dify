import type {
  AgentCallCandidateRef,
  CallTargetCardResponse,
  CallTargetIdentity,
  CallTargetListItem,
} from '@dify/contracts/api/console/agent/types.gen'
import { zAgentAppComposerResponse } from '@dify/contracts/api/console/agent/zod.gen'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import agentV2 from '@/i18n/locales/en-US/agent-v-2.json'
import app from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import contacts from '@/i18n/locales/en-US/contacts.json'
import requestErrors from '@/i18n/locales/en-US/request-errors.json'
import workflowAgent from '@/i18n/locales/en-US/workflow-agent.json'
import jaRoster from '@/i18n/locales/ja-JP/agent-roster.json'
import zhRoster from '@/i18n/locales/zh-Hans/agent-roster.json'
import {
  createExternalAgentAsset,
  createExternalAgentCapabilities,
  createExternalAgentDetail,
} from '@/test/console/external-agents'
import { TEST_AGENT_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, networkError, setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/navigation'
import { AgentCallAgents } from '..'

vi.unmock('react-i18next')

const publishedAgent: CallTargetListItem = {
  target: { id: '11111111-1111-4111-8111-111111111112', kind: 'dify' },
  name: 'Published research agent',
  version_id: '11111111-1111-4111-8111-111111111113',
}
const publishedAgentRole = 'Research'
const unpublishedPrompt = 'Private draft instructions.'
const publishedCard: CallTargetCardResponse = {
  target: publishedAgent.target,
  can_edit: true,
  card: {
    name: publishedAgent.name,
    description: 'Find sources and summarize the evidence.',
    version_id: publishedAgent.version_id,
    version: '7',
    input_modes: ['text/plain'],
    output_modes: ['text/plain'],
    inputs: [],
    skills: [
      {
        id: 'research',
        name: 'Source research',
        description: 'Find sources for a research topic.',
        input_modes: [],
        output_modes: [],
        examples: [],
      },
    ],
  },
}
const externalAgent: CallTargetListItem = {
  target: { id: '22222222-2222-4222-8222-222222222222', kind: 'external' },
  name: 'Contract review agent',
  version_id: '33333333-3333-4333-8333-333333333333',
}
const disabledAgent: CallTargetIdentity = {
  id: '44444444-4444-4444-8444-444444444444',
  kind: 'external',
}
const disabledAgentName = 'Inactive support agent'
const disconnectedAgent: CallTargetIdentity = {
  id: '55555555-5555-4555-8555-555555555555',
  kind: 'external',
}
const disconnectedAgentName = 'Legacy shipping service'
const externalAgentNames = new Map([
  [externalAgent.target.id, externalAgent.name],
  [disabledAgent.id, disabledAgentName],
  [disconnectedAgent.id, disconnectedAgentName],
])
const deletedAgent: CallTargetIdentity = {
  id: '66666666-6666-4666-8666-666666666666',
  kind: 'dify',
}
const deletedAgentName = 'Delivery analyst'
const candidates: AgentCallCandidateRef[] = [
  { agent_id: publishedAgent.target.id, kind: publishedAgent.target.kind },
  { agent_id: disabledAgent.id, kind: disabledAgent.kind },
]
const fake = setupFakeApi({
  console: {
    agent: {
      inviteOptions: {
        get: () => ({
          data: [
            {
              id: publishedAgent.target.id,
              name: publishedAgent.name,
              role: publishedAgentRole,
              description: '',
              agent_kind: 'dify_agent',
              scope: 'roster',
              source: 'workflow',
              status: 'active',
            },
          ],
          has_more: false,
          page: 1,
          limit: 20,
          total: 1,
        }),
      },
      byAgentId: {
        composer: {
          get: () =>
            zAgentAppComposerResponse.parse({
              variant: 'agent_app',
              active_config_is_published: false,
              active_config_snapshot: {
                id: publishedAgent.version_id,
                version: 7,
                created_at: Date.UTC(2026, 10, 12, 12) / 1000,
              },
              save_options: [],
              agent: {
                id: publishedAgent.target.id,
                name: publishedAgent.name,
                description: '',
                scope: 'roster',
                status: 'active',
              },
              agent_soul: { schema_version: 1, prompt: { system_prompt: unpublishedPrompt } },
            }),
          callAgents: {
            get: ({ query }) => ({
              items: [publishedAgent, externalAgent].filter(
                (agent) => !query?.kind || agent.target.kind === query.kind,
              ),
              has_more: false,
              can_connect_external: true,
            }),
            references: {
              get: () => ({
                items: [
                  { ...publishedAgent, state: 'available' },
                  { ...externalAgent, state: 'available' },
                  { target: disabledAgent, name: disabledAgentName, state: 'disabled' },
                  {
                    target: disconnectedAgent,
                    name: disconnectedAgentName,
                    state: 'not_connected',
                  },
                  { target: deletedAgent, name: deletedAgentName, state: 'deleted' },
                ],
              }),
            },
            byKind: {
              byTargetId: {
                card: {
                  get: ({ params }) =>
                    params.kind === 'external'
                      ? {
                          target: externalAgent.target,
                          can_edit: true,
                          card: {
                            ...publishedCard.card,
                            name: externalAgent.name,
                            version_id: externalAgent.version_id,
                            version: '1.0.0',
                            skills: publishedCard.card.skills.map((skill) => ({
                              ...skill,
                              name: 'Contract review',
                            })),
                          },
                        }
                      : publishedCard,
                },
              },
            },
          },
        },
      },
    },
    externalAgents: {
      capabilities: { get: () => createExternalAgentCapabilities() },
      byAgentId: {
        get: ({ params }) => {
          const asset = createExternalAgentAsset({
            id: params.agent_id,
            name: externalAgentNames.get(params.agent_id) ?? externalAgent.name,
            enabled: params.agent_id !== disabledAgent.id,
            ...(params.agent_id === disabledAgent.id && { description: '   ' }),
          })
          const detail = createExternalAgentDetail({ asset })
          return {
            ...detail,
            connection: {
              ...detail.connection,
              has_credential: params.agent_id !== disconnectedAgent.id,
            },
          }
        },
      },
    },
  },
})

async function setup(
  savedCandidates: AgentCallCandidateRef[] = [],
  canReadReferences = true,
  placement: 'top' | 'bottom' = 'bottom',
) {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    fallbackLng: 'en-US',
    resources: {
      'en-US': { agentRoster, agentV2, app, common, contacts, requestErrors, workflowAgent },
      'ja-JP': { agentRoster: jaRoster },
      'zh-Hans': { agentRoster: zhRoster },
    },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper({
    currentWorkspace: { role: canReadReferences ? 'owner' : 'editor' },
    accountProfile: { id: '11111111-1111-4111-8111-111111111111' },
  })
  onTestFinished(() => queryClient.clear())
  const onAdd = vi.fn<(target: CallTargetIdentity) => Promise<boolean>>().mockResolvedValue(true)
  const onRemove = vi
    .fn<(target: AgentCallCandidateRef) => Promise<boolean>>()
    .mockResolvedValue(true)
  const onReplace = vi
    .fn<(previous: AgentCallCandidateRef, target: CallTargetIdentity) => Promise<boolean>>()
    .mockResolvedValue(true)
  const { NavigationProvider } = createTestNavigation()
  await render(
    <NavigationProvider>
      <QueryProvider>
        <I18nextProvider i18n={i18n}>
          <div
            className="w-120 p-8"
            style={{ paddingTop: placement === 'top' ? '80vh' : undefined }}
          >
            <AgentCallAgents
              agentId={TEST_AGENT_ID}
              candidates={savedCandidates}
              canReadReferences={canReadReferences}
              onAdd={canReadReferences ? onAdd : undefined}
              onRemove={canReadReferences ? onRemove : undefined}
              onReplace={canReadReferences ? onReplace : undefined}
            />
          </div>
        </I18nextProvider>
      </QueryProvider>
    </NavigationProvider>,
  )
  return {
    i18n,
    add: page.getByRole('button', { name: 'Add agent', exact: true }),
    picker: page.getByRole('dialog', { name: 'Select an agent', exact: true }),
    onAdd,
    onRemove,
    onReplace,
  }
}

it.each(['bottom', 'top'] as const)(
  'focuses search when Add agent opens on the %s',
  async (side) => {
    await page.viewport(1512, 861)
    const { add, picker } = await setup([], true, side)
    await add.click()
    const search = picker.getByRole('searchbox', { name: 'Search agents' })
    await expect.element(search).toHaveFocus()
    await userEvent.keyboard('zzzz')
    await expect.element(search).toHaveValue('zzzz')
    await expect
      .poll(
        () =>
          picker.element().getBoundingClientRect().top < add.element().getBoundingClientRect().top,
      )
      .toBe(side === 'top')
    await expect
      .poll(() => fake.console.agent.byAgentId.composer.callAgents.get)
      .toHaveBeenCalledWith({
        params: { agent_id: TEST_AGENT_ID },
        query: { page: 1, limit: 10, keyword: 'zzzz' },
      })
    await userEvent.keyboard('{Escape}')
    await expect.element(search).toHaveValue('')
    await expect.element(search).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    await expect.element(picker).not.toBeInTheDocument()
    await expect.element(add).toHaveFocus()
  },
)

it('leaves Escape to the IME while composing a search opened from the keyboard', async () => {
  const { add, picker } = await setup()
  add.element().focus()
  await userEvent.keyboard('{Enter}')
  const search = picker.getByRole('searchbox', { name: 'Search agents' })
  await expect.element(search).toHaveFocus()
  const input = search.element()
  input.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true }))
  await userEvent.keyboard('ni')
  input.dispatchEvent(
    new KeyboardEvent('keydown', { key: 'Escape', isComposing: true, bubbles: true }),
  )
  await expect.element(search).toHaveFocus()
  await expect.element(search).toHaveValue('ni')
  input.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true, data: 'ni' }))
  await expect
    .poll(() => fake.console.agent.byAgentId.composer.callAgents.get)
    .toHaveBeenCalledWith({
      params: { agent_id: TEST_AGENT_ID },
      query: { page: 1, limit: 10, keyword: 'ni' },
    })
})

it.each([
  ['en-US', 'No agents found.'],
  ['zh-Hans', '未找到 Agent。'],
  ['ja-JP', 'エージェントが見つかりません。'],
])('shows the localized empty search message in %s', async (language, message) => {
  const { add, i18n } = await setup()
  await i18n.changeLanguage(language)
  await add.click()
  const picker = page.getByRole('dialog')
  await expect.element(picker.getByText(publishedAgent.name)).toBeVisible()
  fake.console.agent.byAgentId.composer.callAgents.get.mockReturnValueOnce({
    items: [],
    has_more: false,
    can_connect_external: true,
  })
  await userEvent.keyboard('zzzz')
  await expect.element(picker.getByRole('status')).toHaveTextContent(message)
  await userEvent.keyboard('{Escape}')
  await expect.element(picker.getByText(publishedAgent.name)).toBeVisible()
})

it('centers a name without a role and keeps the External badge below its name', async () => {
  fake.console.agent.inviteOptions.get.mockReturnValueOnce({
    data: [],
    has_more: false,
    page: 1,
    limit: 20,
    total: 0,
  })
  const { add, picker } = await setup()
  await add.click()
  const option = picker.getByRole('button', { name: new RegExp(publishedAgent.name) })
  const name = option.getByText(publishedAgent.name)
  const avatar = option.getByText('🤖')
  const external = picker.getByRole('button', { name: new RegExp(externalAgent.name) })
  const badge = external.getByText('External', { exact: true })
  await expect.element(avatar).toBeVisible()
  await expect.element(badge).toBeVisible()
  const nameRect = name.element().getBoundingClientRect()
  const avatarRect = avatar.element().getBoundingClientRect()
  expect(nameRect.top + nameRect.height / 2).toBeCloseTo(avatarRect.top + avatarRect.height / 2)
  expect(badge.element().getBoundingClientRect().top).toBeGreaterThanOrEqual(
    external.getByText(externalAgent.name).element().getBoundingClientRect().bottom,
  )
})

it('resolves saved targets independently and passes the selected callable identity to Composer', async () => {
  const { add, picker, onAdd } = await setup(candidates)
  const requests = fake.console.agent.byAgentId.composer.callAgents
  const disabledRow = page.getByRole('listitem').filter({ hasText: disabledAgentName })
  await expect.element(disabledRow.getByText('Disabled', { exact: true })).toBeVisible()
  await expect.element(page.getByText('No agents yet', { exact: true })).not.toBeInTheDocument()
  expect(requests.references.get).toHaveBeenCalledWith({ params: { agent_id: TEST_AGENT_ID } })
  expect(requests.get).not.toHaveBeenCalled()

  await add.click()
  const added = picker.getByRole('button', { name: new RegExp(publishedAgent.name) })
  await expect.element(added).toBeDisabled()
  await expect.element(added.getByText('Added', { exact: true })).toBeVisible()

  await picker.getByRole('tab', { name: 'External', exact: true }).click()
  await expect.element(added).not.toBeInTheDocument()
  await picker.getByRole('button', { name: new RegExp(externalAgent.name) }).click()
  expect(onAdd).toHaveBeenCalledExactlyOnceWith(externalAgent.target)
  await expect.element(picker).not.toBeInTheDocument()
  await expect.element(disabledRow).toBeVisible()
})

it('hides the role of the hovered row and keeps disabled status visible', async () => {
  await setup(candidates)
  const publishedRow = page.getByRole('listitem').filter({ hasText: publishedAgent.name })
  const role = publishedRow.getByText(publishedAgentRole, { exact: true })
  const disabledRow = page.getByRole('listitem').filter({ hasText: disabledAgentName })

  await expect.element(role).toBeVisible()
  await publishedRow.hover()
  await expect.element(role).not.toBeVisible()

  await disabledRow.hover()
  await expect.element(role).toBeVisible()
  await expect.element(disabledRow.getByText('Disabled', { exact: true })).toBeVisible()
})

it('replaces disconnected or deleted agents using the same picker as Add agent', async () => {
  const { picker, onAdd, onRemove, onReplace } = await setup([
    ...candidates,
    { agent_id: disconnectedAgent.id, kind: disconnectedAgent.kind },
    { agent_id: deletedAgent.id, kind: deletedAgent.kind },
  ])
  const disabled = page.getByRole('listitem').filter({ hasText: disabledAgentName })
  const disconnected = page.getByRole('listitem').filter({ hasText: disconnectedAgentName })
  const deleted = page.getByRole('listitem').filter({ hasText: deletedAgentName })
  const disconnectedStatus = disconnected.getByText('Not connected', { exact: true })
  const deletedStatus = deleted.getByText('Deleted', { exact: true })

  await expect.element(disconnectedStatus).toBeVisible()
  await expect.element(deletedStatus).toBeVisible()

  await disabled.hover()
  await expect.element(disabled.getByText('Disabled', { exact: true })).toBeVisible()
  await expect
    .element(disabled.getByRole('button', { name: `Remove ${disabledAgentName}` }))
    .toBeVisible()
  await expect
    .element(disabled.getByRole('button', { name: 'Select agent' }))
    .not.toBeInTheDocument()

  await disconnected.hover()
  await expect.element(disconnectedStatus).not.toBeVisible()
  await expect.element(disconnected.getByRole('button', { name: 'Select agent' })).toBeVisible()

  await deleted.hover()
  await expect.element(disconnectedStatus).toBeVisible()
  await expect.element(deletedStatus).not.toBeVisible()
  await deleted.getByRole('button', { name: 'Select agent' }).click()
  const search = picker.getByRole('searchbox', { name: 'Search agents', exact: true })
  await search.click()
  await expect.element(search).toHaveFocus()
  await picker.getByRole('button', { name: new RegExp(externalAgent.name) }).click()
  await expect.element(picker).not.toBeInTheDocument()
  expect(onReplace).toHaveBeenCalledExactlyOnceWith(
    { agent_id: deletedAgent.id, kind: deletedAgent.kind },
    externalAgent.target,
  )
  expect(onAdd).not.toHaveBeenCalled()
  expect(onRemove).not.toHaveBeenCalled()
})

// spec: agent-v2-authoring/retry-loading-a-configured-agent
it.each([publishedAgent, externalAgent])(
  'retries a failed $target.kind Card in the open details dialog',
  async ({ target, name }) => {
    const getCard = fake.console.agent.byAgentId.composer.callAgents.byKind.byTargetId.card.get
    getCard.mockRejectedValueOnce(networkError())
    await setup([{ agent_id: target.id, kind: target.kind }])
    await page.getByRole('listitem').getByText(name, { exact: true }).click()
    const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
    await details.getByRole('button', { name: 'Retry' }).click()
    await expect.element(details.getByRole('heading', { name, exact: true })).toBeVisible()
    expect(getCard).toHaveBeenCalledTimes(2)
    expect(getCard).toHaveBeenLastCalledWith({
      params: { agent_id: TEST_AGENT_ID, kind: target.kind, target_id: target.id },
    })
  },
)

// spec: agent-v2-authoring/access-to-an-agent-card-is-denied
it('distinguishes denied access from a transient failure without offering Retry', async () => {
  fake.console.agent.byAgentId.composer.callAgents.byKind.byTargetId.card.get.mockRejectedValueOnce(
    apiError({ status: 403, message: 'Forbidden' }),
  )
  await setup(candidates)
  await page.getByRole('listitem').getByText(publishedAgent.name, { exact: true }).click()
  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  await expect.element(details.getByText('No access')).toBeVisible()
  await expect.element(details.getByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
})

it('offers replacement and shows the published Dify card and version side by side', async () => {
  await page.viewport(1315, 873)
  const { picker, onReplace } = await setup(candidates)
  const row = page.getByRole('listitem').filter({ hasText: publishedAgent.name })
  await row.hover()
  const select = row.getByRole('button', { name: 'Select agent', exact: true })
  await expect.element(select).toBeVisible()
  await select.click()
  await expect.element(picker).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(picker).not.toBeInTheDocument()

  await row.getByRole('button', { name: publishedAgent.name, exact: true }).click()
  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  const about = details.getByRole('heading', { name: 'About this agent', exact: true })
  const version = details.getByRole('heading', { name: 'Published version', exact: true })
  await expect.element(about).toBeVisible()
  await expect.element(version).toBeVisible()
  const aboutBounds = about.element().getBoundingClientRect()
  const versionBounds = version.element().getBoundingClientRect()
  expect(versionBounds.left).toBeGreaterThan(aboutBounds.right)
  expect(versionBounds.top).toBeLessThan(aboutBounds.bottom)
  await expect
    .element(details.getByText(publishedCard.card.description, { exact: true }))
    .toBeVisible()
  await expect
    .element(details.getByRole('button', { name: 'Source research', exact: true }))
    .toBeVisible()
  await expect.element(details.getByText('v7', { exact: true })).toBeVisible()
  await expect.element(details.getByText('Nov 12, 2026', { exact: true })).toBeVisible()
  await expect
    .element(details.getByRole('link', { name: 'Edit in Agents', exact: true }))
    .toHaveAttribute('href', `/agents/${publishedAgent.target.id}/configure`)
  await expect
    .element(details.getByText(unpublishedPrompt, { exact: true }))
    .not.toBeInTheDocument()
  expect(onReplace).not.toHaveBeenCalled()
})

it('shows the Dify card without an edit link when the target denies edit permission', async () => {
  fake.console.agent.byAgentId.composer.callAgents.byKind.byTargetId.card.get.mockReturnValueOnce({
    ...publishedCard,
    can_edit: false,
  })
  await setup(candidates)
  await page.getByRole('listitem').getByText(publishedAgent.name, { exact: true }).click()
  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  await expect.element(details.getByRole('heading', { name: publishedAgent.name })).toBeVisible()
  await expect
    .element(details.getByRole('link', { name: 'Edit in Agents' }))
    .not.toBeInTheDocument()
})

it('keeps the external Agent Card and Published version side by side on a narrower desktop', async () => {
  await page.viewport(900, 873)
  await setup([{ agent_id: externalAgent.target.id, kind: externalAgent.target.kind }])
  await page.getByRole('listitem').getByText(externalAgent.name, { exact: true }).click()
  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  const about = details.getByRole('heading', { name: 'About this agent', exact: true })
  const version = details.getByRole('heading', { name: 'Published version', exact: true })
  await expect.element(about).toBeVisible()
  expect(details.getByText('Published', { exact: true }).all()).toHaveLength(2)
  const aboutBounds = about.element().getBoundingClientRect()
  const versionBounds = version.element().getBoundingClientRect()
  expect(versionBounds.left).toBeGreaterThan(aboutBounds.right)
  expect(versionBounds.top).toBeLessThan(aboutBounds.bottom)
  await expect
    .element(details.getByRole('button', { name: 'Contract review', exact: true }))
    .toBeVisible()
  for (const [label, value] of Object.entries({ Version: '1.0.0', Published: '—' })) {
    const field = details.getByText(value, { exact: true })
    await expect.element(field).toBeVisible()
    const versionLabel = details.getByText(label, { exact: true }).last()
    const labelBounds = versionLabel.element().getBoundingClientRect()
    const fieldBounds = field.element().getBoundingClientRect()
    expect(fieldBounds.left).toBeGreaterThan(labelBounds.right)
    expect(fieldBounds.top).toBeCloseTo(labelBounds.top)
  }
  await expect
    .element(details.getByRole('link', { name: 'Edit in Agents', exact: true }))
    .toHaveAttribute('href', `/external-agent/${externalAgent.target.id}/overview`)
})

it('opens disconnected external Agent details separately from the replacement picker', async () => {
  const { picker, onReplace } = await setup([
    { agent_id: disconnectedAgent.id, kind: disconnectedAgent.kind },
  ])
  const row = page.getByRole('listitem').filter({ hasText: disconnectedAgentName })
  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  await row.getByText(disconnectedAgentName, { exact: true }).click()
  await expect
    .element(details.getByRole('heading', { name: disconnectedAgentName, exact: true }))
    .toBeVisible()
  await expect.element(picker).not.toBeInTheDocument()

  await details.getByRole('button', { name: 'Close', exact: true }).click()
  await expect.element(details).not.toBeInTheDocument()
  await row.hover()
  await row.getByRole('button', { name: 'Select agent', exact: true }).click()
  await expect.element(picker).toBeVisible()
  await expect.element(details).not.toBeInTheDocument()
  expect(onReplace).not.toHaveBeenCalled()
})

it('recovers an external connection after a temporary service outage', async () => {
  fake.console.externalAgents.byAgentId.get.mockRejectedValueOnce(
    apiError({ status: 503, message: 'Service unavailable' }),
  )
  await setup([{ agent_id: externalAgent.target.id, kind: externalAgent.target.kind }], false)
  await page.getByRole('listitem').getByRole('button').first().click()
  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  await details.getByRole('button', { name: 'Retry' }).click()
  await expect
    .element(details.getByRole('heading', { name: externalAgent.name, exact: true }))
    .toBeVisible()
})

it('opens readable external Agent details without the parent reference status', async () => {
  await setup([{ agent_id: externalAgent.target.id, kind: externalAgent.target.kind }], false)
  const row = page.getByRole('listitem')
  const externalDetail = fake.console.externalAgents.byAgentId.get
  expect(externalDetail).not.toHaveBeenCalled()
  await row.getByRole('button').click()
  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  await expect
    .element(details.getByRole('heading', { name: externalAgent.name, exact: true }))
    .toBeVisible()
  await expect
    .element(details.getByRole('link', { name: 'Edit in Agents' }))
    .not.toBeInTheDocument()
  expect(externalDetail).toHaveBeenCalledWith({ params: { agent_id: externalAgent.target.id } })
  expect(fake.console.agent.byAgentId.composer.callAgents.references.get).not.toHaveBeenCalled()
})

it('shows an in-dialog status when a disconnected external Agent has no readable connection', async () => {
  fake.console.externalAgents.byAgentId.get.mockRejectedValue(
    apiError({ status: 404, message: 'Connection not found' }),
  )
  await setup([{ agent_id: disconnectedAgent.id, kind: disconnectedAgent.kind }])
  await page.getByRole('listitem').getByText(disconnectedAgentName, { exact: true }).click()
  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  await expect
    .element(details.getByRole('status'))
    .toHaveTextContent('Agent details are unavailable. Check your access or select another agent.')
})

it('opens read-only details from a disabled row and keeps Remove a separate action', async () => {
  const { onRemove } = await setup(candidates)
  const row = page.getByRole('listitem').filter({ hasText: disabledAgentName })
  await row.getByText('Disabled', { exact: true }).click()

  const details = page.getByRole('dialog', { name: 'Agent details', exact: true })
  await expect
    .element(details.getByRole('heading', { name: disabledAgentName, exact: true }))
    .toBeVisible()
  await expect.element(details.getByText('Disabled', { exact: true })).toBeVisible()
  await expect.element(details.getByText('About this agent')).not.toBeInTheDocument()
  await expect.element(details.getByRole('switch')).not.toBeInTheDocument()
  expect(onRemove).not.toHaveBeenCalled()

  await details.getByRole('button', { name: 'Close', exact: true }).click()
  await expect.element(details).not.toBeInTheDocument()
  await row.hover()
  await row.getByRole('button', { name: `Remove ${disabledAgentName}`, exact: true }).click()
  expect(onRemove).toHaveBeenCalledExactlyOnceWith({
    agent_id: disabledAgent.id,
    kind: disabledAgent.kind,
  })
  await expect.element(details).not.toBeInTheDocument()
})

it('keeps Connect visible while switching to External but hides it on Dify', async () => {
  const { add, picker } = await setup()
  const connect = picker.getByRole('button', { name: 'Connect external agent' })
  await add.click()
  await expect.element(connect).toBeEnabled()
  await picker.getByRole('tab', { name: 'Dify' }).click()
  await expect.element(connect).not.toBeInTheDocument()
  await expect.element(picker.getByText(publishedAgent.name)).toBeVisible()

  const next = hold(fake.console.agent.byAgentId.composer.callAgents.get)
  await picker.getByRole('tab', { name: 'External' }).click()
  await next.arrived
  await expect.element(picker.getByRole('status', { name: 'Loading' })).toBeVisible()
  await expect.element(picker.getByText(publishedAgent.name)).not.toBeInTheDocument()
  await expect.element(connect).toBeVisible()
  await expect.element(connect).toBeDisabled()
  next.resolve({ items: [externalAgent], has_more: false, can_connect_external: true })
  await expect.element(picker.getByText(externalAgent.name)).toBeVisible()
  await expect.element(connect).toBeEnabled()
})

it('keeps Connect visible during an All search until the server withdraws permission', async () => {
  const { add, picker } = await setup()
  const connect = picker.getByRole('button', { name: 'Connect external agent' })
  await add.click()
  await expect.element(connect).toBeEnabled()
  const next = hold(fake.console.agent.byAgentId.composer.callAgents.get)
  await userEvent.keyboard('research')
  await next.arrived
  await expect.element(picker.getByRole('status', { name: 'Loading' })).toBeVisible()
  await expect.element(connect).toBeVisible()
  next.resolve({ items: [publishedAgent], has_more: false, can_connect_external: false })
  await expect.element(picker.getByText(publishedAgent.name)).toBeVisible()
  await expect.element(connect).not.toBeInTheDocument()
})

it('does not infer permission to connect from the workspace capability', async () => {
  const next = hold(fake.console.agent.byAgentId.composer.callAgents.get)
  const { add, picker } = await setup()
  const connect = picker.getByRole('button', { name: 'Connect external agent' })
  await add.click()
  await next.arrived
  await expect.element(picker.getByRole('status', { name: 'Loading' })).toBeVisible()
  await expect.element(connect).not.toBeInTheDocument()
  next.resolve({ items: [externalAgent], has_more: false, can_connect_external: false })
  await expect.element(picker.getByText(externalAgent.name)).toBeVisible()
  await expect.element(connect).not.toBeInTheDocument()
})

it('opens the connection dialog from the picker and restores its anchor when the dialog closes', async () => {
  const { add, picker } = await setup()
  const section = page.getByRole('region', { name: 'Call agents', exact: true })
  await expect.element(section.getByText('No agents yet', { exact: true })).toBeVisible()
  await expect
    .element(section.getByText('Delegate tasks and use the returned results.', { exact: true }))
    .toBeVisible()
  await add.click()
  await picker.getByRole('button', { name: 'Connect external agent', exact: true }).click()

  const connection = page.getByRole('dialog', { name: 'Connect external agent', exact: true })
  await expect
    .element(connection.getByRole('textbox', { name: 'A2A endpoint', exact: true }))
    .toHaveFocus()
  await expect.element(picker).not.toBeInTheDocument()

  await userEvent.keyboard('{Escape}')
  await expect.element(connection).not.toBeInTheDocument()
  await expect.element(add).toHaveFocus()

  await userEvent.keyboard('{Enter}')
  await expect.element(picker.getByRole('searchbox', { name: 'Search agents' })).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(picker).not.toBeInTheDocument()
  await expect.element(add).toHaveFocus()
})
