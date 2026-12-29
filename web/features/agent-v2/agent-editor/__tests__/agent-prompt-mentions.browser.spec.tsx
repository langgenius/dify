import type {
  AgentCallCandidateRef,
  CallTargetIdentity,
  CallTargetListItem,
} from '@dify/contracts/api/console/agent/types.gen'
import { createInstance } from 'i18next'
import { useState } from 'react'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { agentComposerPromptAtom } from '@/features/agent-v2/agent-composer/store-modules/prompt'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import agentV2 from '@/i18n/locales/en-US/agent-v-2.json'
import common from '@/i18n/locales/en-US/common.json'
import requestErrors from '@/i18n/locales/en-US/request-errors.json'
import workflowAgent from '@/i18n/locales/en-US/workflow-agent.json'
import { consoleQuery } from '@/service/console'
import {
  createExternalAgentAsset,
  createExternalAgentCapabilities,
  createExternalAgentDetail,
} from '@/test/console/external-agents'
import { TEST_AGENT_ID } from '@/test/console/ids'
import { setupFakeApi } from '@/test/fake-api'
import { render } from '@/test/render-with-router'
import { AgentCallAgents } from '../configuration/call-agents'
import { AgentConfigApiContextProvider } from '../configuration/config-context'
import { AgentPromptEditor } from '../configuration/prompt-editor'
import { createAgentPromptEnvironment } from './agent-prompt-editor-test-env'
import { connectExternalAgent, externalAgentConnection } from './external-agent-connection'

vi.unmock('react-i18next')

const nativeAgent: CallTargetListItem = {
  target: { id: '11111111-1111-4111-8111-111111111111', kind: 'dify' },
  name: 'Planning assistant',
  version_id: '11111111-1111-4111-8111-111111111112',
}
const externalAgent: CallTargetListItem = {
  target: { id: '22222222-2222-4222-8222-222222222222', kind: 'external' },
  name: 'Review assistant',
  version_id: '22222222-2222-4222-8222-222222222223',
}
const availableAgents = [nativeAgent, externalAgent]
const toCandidate = ({ id, kind }: CallTargetIdentity): AgentCallCandidateRef => ({
  agent_id: id,
  kind,
})
const promptReference = (agent: CallTargetListItem) => `[§agent:${agent.target.id}:${agent.name}§]`

let savedCandidates: AgentCallCandidateRef[]
let canConnectExternal: boolean

const workflow = { appId: TEST_AGENT_ID, nodeId: 'agent-node' }
const fake = setupFakeApi({
  console: {
    apps: {
      byAppId: {
        workflows: {
          draft: {
            nodes: {
              byNodeId: {
                agentComposer: {
                  callAgents: {
                    get: () => ({
                      items: [externalAgent],
                      has_more: false,
                      can_connect_external: false,
                    }),
                    references: {
                      get: () => ({ items: [{ ...externalAgent, state: 'available' }] }),
                    },
                  },
                },
              },
            },
          },
        },
      },
    },
    agent: {
      inviteOptions: {
        get: () => ({
          data: [
            {
              id: nativeAgent.target.id,
              name: nativeAgent.name,
              role: 'Planning',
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
              items: availableAgents.filter(
                (agent) =>
                  (!query?.kind || agent.target.kind === query.kind) &&
                  (!query?.keyword ||
                    agent.name.toLowerCase().includes(query.keyword.toLowerCase())),
              ),
              has_more: false,
              can_connect_external: canConnectExternal,
            }),
            references: {
              get: () => ({
                items: availableAgents
                  .filter((agent) =>
                    savedCandidates.some((candidate) => candidate.agent_id === agent.target.id),
                  )
                  .map((agent) => ({ ...agent, state: 'available' as const })),
              }),
            },
          },
        },
      },
    },
    externalAgents: {
      ...externalAgentConnection(externalAgent.target.id),
      capabilities: { get: () => createExternalAgentCapabilities() },
      byAgentId: {
        get: () =>
          createExternalAgentDetail({
            asset: createExternalAgentAsset({
              id: externalAgent.target.id,
              name: externalAgent.name,
            }),
          }),
      },
    },
  },
})

async function setup({
  prompt = '',
  existing = [],
  canConnect = false,
  inWorkflow = false,
}: {
  inWorkflow?: boolean
  prompt?: string
  existing?: CallTargetListItem[]
  canConnect?: boolean
} = {}) {
  await page.viewport(1315, 873)
  savedCandidates = existing.map(({ target }) => toCandidate(target))
  canConnectExternal = canConnect
  const onAdd = vi.fn<(target: CallTargetIdentity) => Promise<boolean>>().mockResolvedValue(true)
  const onRemove = vi
    .fn<(candidate: AgentCallCandidateRef) => Promise<boolean>>()
    .mockResolvedValue(true)
  const { wrap, store, queryClient } = createAgentPromptEnvironment({ draft: { prompt } })
  onTestFinished(() => queryClient.clear())
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    keySeparator: false,
    interpolation: { escapeValue: false },
    resources: { 'en-US': { agentRoster, agentV2, common, requestErrors, workflowAgent } },
  })

  function refreshReferences() {
    return queryClient.invalidateQueries({
      queryKey: inWorkflow
        ? consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.callAgents.references.get.queryKey(
            {
              input: { params: { app_id: workflow.appId, node_id: workflow.nodeId } },
            },
          )
        : consoleQuery.agent.byAgentId.composer.callAgents.references.get.queryKey({
            input: { params: { agent_id: TEST_AGENT_ID } },
          }),
    })
  }

  function ConfigurePanel() {
    const [candidates, setCandidates] = useState(savedCandidates)

    async function updateCandidates(next: AgentCallCandidateRef[]) {
      savedCandidates = next
      setCandidates(next)
      await refreshReferences()
    }

    async function addCandidate(target: CallTargetIdentity) {
      const saved = await onAdd(target)
      if (saved) await updateCandidates([...savedCandidates, toCandidate(target)])
      return saved
    }

    async function removeCandidate(candidate: AgentCallCandidateRef) {
      const saved = await onRemove(candidate)
      if (saved)
        await updateCandidates(
          savedCandidates.filter(({ agent_id }) => agent_id !== candidate.agent_id),
        )
      return saved
    }

    return (
      <div className="w-140 p-4">
        <AgentPromptEditor
          callAgents={{
            agentId: TEST_AGENT_ID,
            candidates,
            canReadReferences: true,
            onAdd: addCandidate,
          }}
        />
        <AgentCallAgents
          agentId={TEST_AGENT_ID}
          canReadReferences
          candidates={candidates}
          onAdd={addCandidate}
          onRemove={removeCandidate}
        />
      </div>
    )
  }

  await render(
    wrap(
      <I18nextProvider i18n={i18n}>
        {inWorkflow ? (
          <AgentConfigApiContextProvider value={{ agentId: 'agent-prompt', workflow }}>
            <ConfigurePanel />
          </AgentConfigApiContextProvider>
        ) : (
          <ConfigurePanel />
        )}
      </I18nextProvider>,
    ),
  )
  return {
    editor: page.getByRole('textbox', { name: 'Prompt', exact: true }),
    picker: page.getByRole('dialog', { name: 'Select an agent', exact: true }),
    roster: page.getByRole('region', { name: 'Call agents', exact: true }),
    readPrompt: () => store.get(agentComposerPromptAtom),
    refreshReferences,
    onAdd,
    onRemove,
  }
}

it.each(availableAgents)(
  'inserts $name at the typed @ and keeps it callable after removing the reference',
  async (agent) => {
    const { editor, picker, roster, readPrompt, onAdd } = await setup()
    await editor.fill('Review  now')
    await userEvent.keyboard('{ArrowLeft}{ArrowLeft}{ArrowLeft}{ArrowLeft}')
    await userEvent.keyboard('@')
    await expect.element(picker.getByRole('searchbox', { name: 'Search agents' })).toHaveFocus()
    await picker.getByRole('button', { name: new RegExp(agent.name) }).click()
    await expect.element(picker).not.toBeInTheDocument()
    await expect.element(editor.getByText(agent.name, { exact: true })).toBeVisible()
    await expect.element(roster.getByText(agent.name, { exact: true })).toBeVisible()
    await expect.poll(readPrompt).toBe(`Review ${promptReference(agent)} now`)
    expect(onAdd).toHaveBeenCalledExactlyOnceWith(agent.target)

    await editor.fill('Review now')
    await expect.poll(readPrompt).toBe('Review now')
    await expect.element(editor.getByText(agent.name, { exact: true })).not.toBeInTheDocument()
    await expect.element(roster.getByText(agent.name, { exact: true })).toBeVisible()
  },
)

// spec: agent-v2-authoring/mention-a-callable-agent-in-a-workflow
it('uses the node catalog and reference status for a Workflow @ mention', async () => {
  const { editor, picker, roster, readPrompt, onAdd } = await setup({ inWorkflow: true })
  await editor.click()
  await userEvent.keyboard('@')
  await picker.getByRole('button', { name: new RegExp(externalAgent.name) }).click()
  await expect.poll(readPrompt).toContain(promptReference(externalAgent))
  await expect.element(roster.getByText(externalAgent.name, { exact: true })).toBeVisible()
  expect(onAdd).toHaveBeenCalledExactlyOnceWith(externalAgent.target)
  const calls = fake.console.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.callAgents
  const params = { app_id: workflow.appId, node_id: workflow.nodeId }
  expect(calls.get).toHaveBeenCalledWith(expect.objectContaining({ params }))
  expect(calls.references.get).toHaveBeenCalledWith({ params })
  expect(fake.console.agent.byAgentId.composer.callAgents.get).not.toHaveBeenCalled()
  expect(fake.console.agent.byAgentId.composer.callAgents.references.get).not.toHaveBeenCalled()
})

it('opens the picker from Mention and inserts the chosen Agent at the end of Prompt', async () => {
  const { editor, picker, roster, readPrompt, onAdd } = await setup()
  await editor.fill('Review today')
  await userEvent.keyboard('{Home}')
  await page.getByRole('button', { name: 'Mention', exact: true }).click()

  await expect.element(picker.getByRole('searchbox', { name: 'Search agents' })).toHaveFocus()
  expect(readPrompt()).toBe('Review today @')
  await picker.getByRole('button', { name: new RegExp(nativeAgent.name) }).click()
  await expect.element(picker).not.toBeInTheDocument()
  await expect.element(editor.getByText(nativeAgent.name, { exact: true })).toBeVisible()
  await expect.element(roster.getByText(nativeAgent.name, { exact: true })).toBeVisible()
  await expect
    .poll(() => readPrompt().trimEnd())
    .toBe(`Review today ${promptReference(nativeAgent)}`)
  expect(onAdd).toHaveBeenCalledExactlyOnceWith(nativeAgent.target)
})

it('marks Prompt references Added and reuses saved Call agents without another save', async () => {
  const { editor, picker, roster, readPrompt, onAdd } = await setup({
    prompt: `${promptReference(nativeAgent)} then `,
    existing: availableAgents,
  })
  await editor.click()
  await userEvent.keyboard('{End}')
  await userEvent.keyboard('@')
  const nativeChoice = picker.getByRole('button', { name: new RegExp(nativeAgent.name) })
  await expect.element(nativeChoice.getByText('Added', { exact: true })).toBeVisible()
  await expect.element(nativeChoice).toBeDisabled()
  const externalChoice = picker.getByRole('button', { name: new RegExp(externalAgent.name) })
  await expect.element(externalChoice).toBeEnabled()
  await externalChoice.click()
  await expect.element(picker).not.toBeInTheDocument()
  await expect.element(editor.getByText(externalAgent.name, { exact: true })).toBeVisible()
  await expect.element(roster.getByText(externalAgent.name, { exact: true })).toBeVisible()
  await expect
    .poll(() => readPrompt().trimEnd())
    .toBe(`${promptReference(nativeAgent)} then ${promptReference(externalAgent)}`)
  expect(onAdd).not.toHaveBeenCalled()
})

it('keeps typed email addresses as text without opening the Agent picker', async () => {
  const { editor, picker, readPrompt, onAdd } = await setup()
  await editor.fill('Contact support')
  await userEvent.keyboard('@example.com')
  await expect.poll(readPrompt).toBe('Contact support@example.com')
  await expect.element(picker).not.toBeInTheDocument()
  expect(fake.console.agent.byAgentId.composer.callAgents.get).not.toHaveBeenCalled()
  expect(onAdd).not.toHaveBeenCalled()
})

it('warns about a removed Call agent and clears the warning when it is added back', async () => {
  const prompt = `Review ${promptReference(nativeAgent)} now`
  const { editor, picker, roster, readPrompt, onAdd, onRemove } = await setup({
    prompt,
    existing: [nativeAgent],
  })
  const chip = editor.getByText(nativeAgent.name, { exact: true })
  const row = roster.getByRole('listitem').filter({ hasText: nativeAgent.name })
  const warning = page.getByText('This agent is no longer in Call agents.', { exact: true })
  await expect.element(chip).toBeVisible()

  await row.hover()
  await row.getByRole('button', { name: 'Remove Planning assistant', exact: true }).click()
  await expect.element(row).not.toBeInTheDocument()
  await chip.hover()
  await expect.element(warning).toBeVisible()
  expect(readPrompt()).toBe(prompt)
  expect(onRemove).toHaveBeenCalledExactlyOnceWith(toCandidate(nativeAgent.target))

  await roster.getByRole('button', { name: 'Add agent', exact: true }).click()
  await picker.getByRole('button', { name: new RegExp(nativeAgent.name) }).click()
  await expect.element(picker).not.toBeInTheDocument()
  await expect.element(row).toBeVisible()
  await chip.hover()
  await expect.element(warning).not.toBeInTheDocument()
  expect(readPrompt()).toBe(prompt)
  expect(onAdd).toHaveBeenCalledExactlyOnceWith(nativeAgent.target)
})

// spec: agent-v2-authoring/warn-about-a-disabled-external-agent-in-the-prompt
it('warns about a disabled external Agent until it becomes available again', async () => {
  fake.console.agent.byAgentId.composer.callAgents.references.get.mockReturnValueOnce({
    items: [{ ...externalAgent, state: 'disabled' }],
  })
  const prompt = `Ask ${promptReference(externalAgent)} to review`
  const { editor, roster, readPrompt, refreshReferences } = await setup({
    prompt,
    existing: [externalAgent],
  })
  const chip = editor.getByText(externalAgent.name, { exact: true })
  const disabled = roster.getByText('Disabled', { exact: true })
  const warning = page.getByText('This agent is disabled.', { exact: true })
  await expect.element(disabled).toBeVisible()
  await chip.hover()
  await expect.element(warning).toBeVisible()
  expect(readPrompt()).toBe(prompt)

  await refreshReferences()
  await expect.element(disabled).not.toBeInTheDocument()
  await expect.element(warning).not.toBeInTheDocument()
  await expect.element(chip).toBeVisible()
  expect(readPrompt()).toBe(prompt)
})

it('keeps the caret text available to retry when adding an Agent fails', async () => {
  const { editor, picker, roster, readPrompt, onAdd } = await setup()
  onAdd.mockResolvedValueOnce(false)
  await editor.click()
  await userEvent.keyboard('@')
  await picker.getByRole('button', { name: new RegExp(nativeAgent.name) }).click()
  await expect.element(picker.getByRole('alert')).toBeVisible()
  expect(readPrompt()).toBe('@')
  await expect.element(roster.getByText('No agents yet', { exact: true })).toBeVisible()
})

it('inserts the connected external Agent at the original @ and makes it callable', async () => {
  fake.console.agent.byAgentId.composer.callAgents.get.mockReturnValueOnce({
    items: [nativeAgent],
    has_more: false,
    can_connect_external: true,
  })
  const { editor, picker, readPrompt, roster, onAdd } = await setup({ canConnect: true })
  await editor.fill('Review  now')
  await userEvent.keyboard('{ArrowLeft}{ArrowLeft}{ArrowLeft}{ArrowLeft}@')
  await connectExternalAgent(picker)
  await expect.element(editor.getByText(externalAgent.name, { exact: true })).toBeVisible()
  await expect.element(roster.getByText(externalAgent.name, { exact: true })).toBeVisible()
  await expect.poll(readPrompt).toBe(`Review ${promptReference(externalAgent)} now`)
  expect(onAdd).toHaveBeenCalledExactlyOnceWith(externalAgent.target)
})

it('opens Connect external agent from the Prompt picker and returns to Prompt on dismissal', async () => {
  const { editor, picker, readPrompt } = await setup({ canConnect: true })
  await editor.click()
  await userEvent.keyboard('@')
  await picker.getByRole('button', { name: 'Connect external agent', exact: true }).click()
  const connection = page.getByRole('dialog', { name: 'Connect external agent', exact: true })
  await expect.element(connection.getByRole('textbox', { name: 'A2A endpoint' })).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(connection).not.toBeInTheDocument()
  await expect.element(editor).toHaveFocus()
  expect(readPrompt()).toBe('@')
})
