import type {
  AgentCallCandidateRef,
  CallTargetIdentity,
  CallTargetListItem,
} from '@dify/contracts/api/console/agent/types.gen'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import agentV2 from '@/i18n/locales/en-US/agent-v-2.json'
import common from '@/i18n/locales/en-US/common.json'
import contacts from '@/i18n/locales/en-US/contacts.json'
import requestErrors from '@/i18n/locales/en-US/request-errors.json'
import {
  createExternalAgentAsset,
  createExternalAgentCapabilities,
  createExternalAgentDetail,
} from '@/test/console/external-agents'
import { TEST_AGENT_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { AgentCallAgents } from '..'

vi.unmock('react-i18next')

const publishedAgent: CallTargetListItem = {
  target: { id: '11111111-1111-4111-8111-111111111112', kind: 'dify' },
  name: 'Published research agent',
  version_id: '11111111-1111-4111-8111-111111111113',
}
const publishedAgentRole = 'Research'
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
          },
        },
      },
    },
    externalAgents: {
      capabilities: { get: () => createExternalAgentCapabilities() },
      byAgentId: {
        get: ({ params }) =>
          createExternalAgentDetail({
            asset: createExternalAgentAsset({
              id: params.agent_id,
              name: params.agent_id === disabledAgent.id ? disabledAgentName : externalAgent.name,
              enabled: params.agent_id !== disabledAgent.id,
            }),
          }),
      },
    },
  },
})

async function setup(savedCandidates: AgentCallCandidateRef[] = []) {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { agentRoster, agentV2, common, contacts, requestErrors } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper({
    currentWorkspace: { role: 'owner' },
    accountProfile: { id: '11111111-1111-4111-8111-111111111111' },
  })
  onTestFinished(() => queryClient.clear())
  const onAdd = vi.fn<(target: CallTargetIdentity) => Promise<boolean>>().mockResolvedValue(true)
  const onRemove = vi
    .fn<(target: AgentCallCandidateRef) => Promise<boolean>>()
    .mockResolvedValue(true)
  await render(
    <QueryProvider>
      <I18nextProvider i18n={i18n}>
        <div className="w-120 p-8">
          <AgentCallAgents
            agentId={TEST_AGENT_ID}
            candidates={savedCandidates}
            canReadReferences
            onAdd={onAdd}
            onRemove={onRemove}
          />
        </div>
      </I18nextProvider>
    </QueryProvider>,
  )
  return {
    add: page.getByRole('button', { name: 'Add agent', exact: true }),
    picker: page.getByRole('dialog', { name: 'Select an agent', exact: true }),
    onAdd,
    onRemove,
  }
}

it('resolves saved targets independently and passes the selected callable identity to Composer', async () => {
  const { add, picker, onAdd } = await setup(candidates)
  const requests = fake.console.agent.byAgentId.composer.callAgents
  const disabledRow = page.getByRole('listitem').filter({ hasText: disabledAgentName })
  await expect.element(disabledRow.getByText('Disabled', { exact: true })).toBeVisible()
  await expect
    .element(page.getByText('No call agents yet', { exact: true }))
    .not.toBeInTheDocument()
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

it('shows saved reference issues and offers replacement only for disconnected or deleted agents', async () => {
  const { picker, onAdd, onRemove } = await setup([
    ...candidates,
    { agent_id: disconnectedAgent.id, kind: disconnectedAgent.kind },
    { agent_id: deletedAgent.id, kind: deletedAgent.kind },
  ])
  const disabled = page.getByRole('listitem').filter({ hasText: disabledAgentName })
  const disconnected = page.getByRole('listitem').filter({ hasText: disconnectedAgentName })
  const deleted = page.getByRole('listitem').filter({ hasText: deletedAgentName })
  const disconnectedStatus = disconnected.getByText('Not connected', { exact: true })
  const deletedStatus = deleted.getByText('Deleted', { exact: true })

  await expect.element(disabled.getByText('Disabled', { exact: true })).toBeVisible()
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
  await picker.getByRole('button', { name: new RegExp(externalAgent.name) }).click()
  await expect.element(picker).not.toBeInTheDocument()
  expect(onAdd).toHaveBeenCalledExactlyOnceWith(externalAgent.target)
  expect(onRemove).toHaveBeenCalledExactlyOnceWith({
    agent_id: deletedAgent.id,
    kind: deletedAgent.kind,
  })
})

it('opens the connection dialog from the picker and restores its anchor when the dialog closes', async () => {
  const { add, picker } = await setup()
  const section = page.getByRole('region', { name: 'Call agents', exact: true })
  await expect.element(section.getByText('No call agents yet', { exact: true })).toBeVisible()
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
