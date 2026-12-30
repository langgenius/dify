import type { ComponentProps } from 'react'
import type { EditorResource } from '@/app/components/workflow/editor-resource/resource'
import type { NodeDefault } from '@/app/components/workflow/types'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { EditorResourceScope } from '@/app/components/workflow/editor-resource/provider'
import { BlockEnum } from '@/app/components/workflow/types'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import common from '@/i18n/locales/en-US/common.json'
import navigation from '@/i18n/locales/en-US/navigation.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import {
  createExternalAgentAsset,
  createExternalAgentCapabilities,
} from '@/test/console/external-agents'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { render } from '@/test/render-with-router'
import { AgentBlockItem } from '../agent-selector'
import { BlockClassification } from '../types'

export type AgentInviteOptionsResponse = Awaited<
  ReturnType<typeof import('@/service/console').consoleClient.agent.inviteOptions.get>
>

export const difyAgent: AgentInviteOptionsResponse['data'][number] = {
  id: 'dify-agent-1',
  name: 'Research Agent',
  description: 'Researches public information.',
  role: 'Researcher',
  icon_type: 'emoji',
  icon: '🤖',
  icon_background: '#FFFFFF',
  active_config_snapshot_id: 'snapshot-1',
  active_config_is_published: false,
  hidden_app_backed: false,
  in_current_workflow_count: 0,
  is_in_current_workflow: false,
  published_node_reference_count: 0,
  published_reference_count: 0,
  tags: [],
  agent_kind: 'dify_agent',
  scope: 'roster',
  source: 'workflow',
  status: 'active',
}

export const mocks = {
  fetchAgents: vi.fn<typeof import('@/service/console').consoleClient.agent.inviteOptions.get>(),
  fetchExternal: vi.fn<typeof import('@/service/console').consoleClient.externalAgents.get>(),
}
const tags = ['Research', 'Finance', 'Support', 'Sales', 'Design', 'Operations', 'Writing'].map(
  (name, index) => ({
    id: `33333333-3333-4333-8333-${String(index).padStart(12, '0')}`,
    name,
    type: 'agent' as const,
  }),
)
export const researchTag = tags[0]!
export const financeTag = tags[1]!
export const supportTag = tags[2]!

export const fake = setupFakeApi({
  console: {
    tags: { get: () => tags },
    externalAgents: {
      get: mocks.fetchExternal,
      capabilities: { get: () => createExternalAgentCapabilities() },
    },
    agent: { inviteOptions: { get: mocks.fetchAgents } },
  },
})

const block: NodeDefault = {
  metaData: {
    classification: BlockClassification.Default,
    sort: 3,
    type: BlockEnum.AgentV2,
    title: 'Agent',
    author: 'Dify',
    description: 'Call an agent.',
  },
  defaultValue: {},
  checkValid: () => ({ isValid: true }),
}

type AgentBlockProps = ComponentProps<typeof AgentBlockItem>

export async function setup(
  resource: EditorResource = {
    kind: 'app',
    collaborationEnabled: false,
    appId: 'workflow-app',
    mode: 'workflow',
  },
) {
  await page.viewport(1100, 750)
  onTestFinished(() => void vi.useRealTimers())
  vi.useFakeTimers({
    shouldAdvanceTime: true,
    toFake: ['setTimeout', 'clearTimeout'],
  })
  const advanceDebounce = () => vi.advanceTimersByTimeAsync(300)
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { agentRoster, common, navigation, workflow } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper({
    currentWorkspace: { role: 'owner' },
  })
  onTestFinished(() => queryClient.clear())
  const onSelect = vi.fn<AgentBlockProps['onSelect']>()
  const onSelectExternal = vi.fn<NonNullable<AgentBlockProps['onSelectExternal']>>()
  const onStartFromScratch = vi.fn()
  await render(
    <QueryProvider>
      <EditorResourceScope resource={resource}>
        <I18nextProvider i18n={i18n}>
          <div className="isolate w-60 p-4">
            <AgentBlockItem
              block={block}
              onSelect={onSelect}
              onSelectExternal={onSelectExternal}
              onStartFromScratch={onStartFromScratch}
            />
          </div>
        </I18nextProvider>
      </EditorResourceScope>
    </QueryProvider>,
  )
  const trigger = page.getByRole('button', { name: /^Agent/ })
  await trigger.click()
  const picker = page.getByRole('dialog', { name: 'Select an agent', exact: true })
  await expect.element(picker).toBeVisible()
  return {
    picker,
    trigger,
    onSelect,
    onSelectExternal,
    onStartFromScratch,
    queryClient,
    advanceDebounce,
  }
}

beforeEach(() => {
  mocks.fetchAgents.mockReset().mockImplementation(async (input) => {
    const keyword = input?.query?.keyword?.toLowerCase() ?? ''
    const data = [difyAgent].filter((agent) => agent.name.toLowerCase().includes(keyword))
    const page = input?.query?.page ?? 1
    if (input?.query?.tag_ids?.includes(researchTag.id)) {
      return {
        data: [{ ...difyAgent, id: `match-${page}`, name: `Research match ${page}` }],
        has_more: page === 1,
        limit: 8,
        page,
        total: 2,
      }
    }
    return { data, has_more: false, limit: 8, page, total: data.length }
  })
  mocks.fetchExternal.mockReset().mockImplementation(async (input) => {
    const items = [
      createExternalAgentAsset({ tags: [researchTag] }),
      createExternalAgentAsset({
        id: '44444444-4444-4444-8444-444444444444',
        name: 'Document Review Agent',
        tags: [researchTag, financeTag],
      }),
      createExternalAgentAsset({
        id: '55555555-5555-4555-8555-555555555555',
        name: 'Invoice Audit Agent',
        enabled: false,
      }),
    ].filter(
      (agent) =>
        (!input?.query?.keyword ||
          agent.name.toLowerCase().includes(input.query.keyword.toLowerCase())) &&
        (input?.query?.tag_ids ?? []).every((id) => agent.tags.some((tag) => tag.id === id)),
    )
    return {
      items,
      total: items.length,
      enabled_count: items.filter((agent) => agent.enabled).length,
      disabled_count: items.filter((agent) => !agent.enabled).length,
      limit: input?.query?.limit ?? 20,
      page: input?.query?.page ?? 1,
    }
  })
})
