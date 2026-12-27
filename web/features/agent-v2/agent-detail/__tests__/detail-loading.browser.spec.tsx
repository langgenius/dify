import { zAgentAppComposerResponse } from '@dify/contracts/api/console/agent/zod.gen'
import { createStore, Provider } from 'jotai'
import { queryClientAtom } from 'jotai-tanstack-query'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { AgentPermission } from '@/features/agent-v2/acl'
import { AgentConfigurePage } from '@/features/agent-v2/agent-editor/roster-page'
import {
  difyRosterInfiniteOptions,
  parseDifyRosterUrlQuery,
} from '@/features/agent-v2/roster/queries'
import {
  createExternalAgentCapabilities,
  createExternalAgentDetail,
} from '@/test/console/external-agents'
import { TEST_AGENT_ID } from '@/test/console/ids'
import {
  createDefaultModelFixture,
  createModelCatalogFixture,
  seedModelProviderQueries,
} from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { seedToolProviders } from '@/test/console/tool-providers'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createFileUploadConfigFixture } from '@/test/fixtures/file-upload-config'
import { createTestNavigation } from '@/test/navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { AgentDetailLayout } from '../layout'
import { AgentDetailSection } from '../navigation'

const agent = createAgentFixture({
  id: TEST_AGENT_ID,
  name: 'Research Agent',
  role: 'Market Analyst',
  permission_keys: Object.values(AgentPermission),
  debug_conversation_id: '00000000-0000-4000-8000-000000000099',
  debug_conversation_has_messages: false,
  debug_conversation_message_count: 0,
})

const calledAgentId = '00000000-0000-4000-8000-000000000055'
const externalCalledAgentId = '00000000-0000-4000-8000-000000000066'

const composer = zAgentAppComposerResponse.parse({
  variant: 'agent_app',
  active_config_is_published: false,
  save_options: [],
  agent: {
    id: TEST_AGENT_ID,
    name: agent.name,
    description: '',
    scope: 'roster',
    status: 'active',
  },
  agent_soul: {
    schema_version: 1,
    model: { model_provider: 'openai', model: 'gpt-4', plugin_id: 'openai' },
    prompt: { system_prompt: 'Analyze market filings accurately.' },
    call_agents: [
      { kind: 'dify', agent_id: calledAgentId },
      { kind: 'external', agent_id: externalCalledAgentId },
    ],
  },
})

const fake = setupFakeApi({
  console: {
    agent: {
      inviteOptions: {
        get: () => ({ data: [], has_more: false, limit: 20, page: 1, total: 0 }),
      },
      byAgentId: {
        get: () => agent,
        composer: {
          get: () => composer,
          callAgents: {
            references: {
              get: () => ({
                items: [
                  {
                    target: { id: calledAgentId, kind: 'dify' as const },
                    name: 'Financial Reviewer',
                    state: 'available' as const,
                  },
                  {
                    target: { id: externalCalledAgentId, kind: 'external' as const },
                    name: 'Partner Bot',
                    state: 'available' as const,
                  },
                ],
              }),
            },
          },
        },
        buildDraft: {
          get: () => {
            throw apiError({ status: 404, message: 'Not found' })
          },
        },
        chatMessages: {
          get: () => ({
            data: [],
            has_more: false,
            limit: 20,
          }),
        },
        difyctlPat: {
          get: () => ({ enabled: false }),
        },
        referencingWorkflows: {
          get: () => ({ data: [] }),
        },
      },
    },
    externalAgents: {
      byAgentId: {
        get: () => createExternalAgentDetail(),
      },
      capabilities: {
        get: () => createExternalAgentCapabilities(),
      },
    },
    files: {
      upload: {
        get: () => createFileUploadConfigFixture(),
      },
    },
    workspaces: {
      current: {
        agents: {
          byAgentId: {
            skills: {
              get: () => ({
                agent_id: TEST_AGENT_ID,
                data: [
                  {
                    id: '00000000-0000-4000-8000-000000000077',
                    name: 'market-brief',
                    display_name: 'Market Brief',
                    description: 'Summarizes filings.',
                    file_count: 1,
                    icon: '',
                    priority: 0,
                    status: 'published',
                    updated_at: 1710000000,
                  },
                ],
                skill_ids: ['00000000-0000-4000-8000-000000000077'],
              }),
            },
          },
        },
        defaultModel: {
          get: () => ({ data: createDefaultModelFixture() }),
        },
        modelProviders: {
          byProvider: {
            models: {
              parameterRules: {
                get: () => ({ data: [] }),
              },
            },
          },
          summary: {
            get: () => ({ data: [], plugins: {} }),
          },
        },
        models: {
          modelTypes: {
            byModelType: {
              get: () => ({ data: [createModelCatalogFixture()] }),
            },
          },
        },
      },
    },
  },
})

async function renderDetail({ seedRosterCache = false }: { seedRosterCache?: boolean } = {}) {
  await page.viewport(1440, 900)
  const { queryClient, wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    features: {
      agent_preview_enabled: true,
      enable_skill: true,
      billing: { subscription: { plan: 'professional' } },
    },
  })
  seedModelProviderQueries(queryClient, [createModelCatalogFixture()])
  seedToolProviders(queryClient, {
    builtInTools: [],
    customTools: [],
    workflowTools: [],
    mcpTools: [],
  })
  if (seedRosterCache) {
    queryClient.setQueryData(difyRosterInfiniteOptions(parseDifyRosterUrlQuery()).queryKey, {
      pageParams: [1],
      pages: [
        {
          data: [
            {
              ...agent,
              active_config_is_published: false,
              is_starred: false,
              published_reference_count: 0,
            },
          ],
          has_more: false,
          limit: 30,
          page: 1,
          publication_counts: { drafts: 1, published: 0 },
          total: 1,
        },
      ],
    })
  }
  const store = createStore()
  store.set(queryClientAtom, queryClient)
  const { wrapper: UrlState } = createNuqsTestWrapper({ hasMemory: true })
  const { NavigationProvider } = createTestNavigation({
    url: `/agents/${TEST_AGENT_ID}/configure`,
    params: { agentId: TEST_AGENT_ID },
  })

  return render(
    <NavigationProvider>
      <ConsoleProvider>
        <Provider store={store}>
          <UrlState>
            <div className="flex h-screen w-screen overflow-hidden bg-background-body">
              <aside className="flex w-60 shrink-0 flex-col bg-components-panel-bg">
                <AgentDetailSection expand />
              </aside>
              <main className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
                <AgentDetailLayout agentId={TEST_AGENT_ID}>
                  <AgentConfigurePage agentId={TEST_AGENT_ID} />
                </AgentDetailLayout>
              </main>
            </div>
          </UrlState>
        </Provider>
      </ConsoleProvider>
    </NavigationProvider>,
  )
}

it('keeps both configure columns aligned from skeleton to loaded with zero spinners for empty build chats', async () => {
  const detailHold = hold(fake.console.agent.byAgentId.get)
  const composerHold = hold(fake.console.agent.byAgentId.composer.get)

  await renderDetail({ seedRosterCache: true })

  await expect.element(page.getByText('Research Agent')).toBeVisible()
  await expect.element(page.getByText('Market Analyst')).toBeVisible()
  await expect
    .element(page.getByRole('region', { name: 'agentV2.agentDetail.sections.configure' }))
    .toBeVisible()
  await expect.element(page.getByRole('status', { name: 'common.loading' })).toBeInTheDocument()
  await expect.element(page.getByRole('progressbar')).not.toBeInTheDocument()

  const loadingHeading = page.getByRole('heading', { name: 'agentV2.agentDetail.configure.title' })
  await expect.element(loadingHeading).toBeVisible()
  const statusContainer = page.getByRole('status', { name: 'common.loading' }).element()
  const loadingLeftRect = statusContainer.children[0]!.getBoundingClientRect()
  const loadingRightRect = statusContainer.children[1]!.getBoundingClientRect()
  const loadingHeadingRect = loadingHeading.element().getBoundingClientRect()

  // Detail resolves while composer is still pending: stays on the exact same two-column skeleton.
  detailHold.release()
  await composerHold.arrived
  await expect.element(page.getByRole('progressbar')).not.toBeInTheDocument()
  const midHeadingRect = loadingHeading.element().getBoundingClientRect()
  expect(midHeadingRect.left).toBeCloseTo(loadingHeadingRect.left, 0)
  expect(midHeadingRect.top).toBeCloseTo(loadingHeadingRect.top, 0)

  // Composer resolves: empty build conversation skips chatMessages.get and renders immediately.
  composerHold.release()
  await expect
    .element(
      page.getByRole('textbox', { name: 'agentV2.agentDetail.configure.build.inputPlaceholder' }),
    )
    .toBeVisible()
  await expect.element(page.getByRole('progressbar')).not.toBeInTheDocument()
  expect(fake.console.agent.byAgentId.chatMessages.get).not.toHaveBeenCalled()

  const loadedRegion = document.querySelector('main section')!
  const loadedLeftRect = loadedRegion.children[0]!.getBoundingClientRect()
  const loadedRightRect = loadedRegion.children[1]!.getBoundingClientRect()
  const loadedHeadingRect = page
    .getByRole('heading', { name: 'agentV2.agentDetail.configure.title' })
    .element()
    .getBoundingClientRect()

  expect(loadedHeadingRect.left).toBeCloseTo(loadingHeadingRect.left, 0)
  expect(loadedHeadingRect.top).toBeCloseTo(loadingHeadingRect.top, 0)
  expect(loadedLeftRect.width).toBeCloseTo(loadingLeftRect.width, 0)
  expect(loadedRightRect.left).toBeCloseTo(loadingRightRect.left, 0)
  expect(loadedRightRect.width).toBeCloseTo(loadingRightRect.width, 0)
})

it('avoids empty-skill, unknown-agent, and premature action flashes while secondary config loads', async () => {
  const skillsHold = hold(fake.console.workspaces.current.agents.byAgentId.skills.get)
  const referencesHold = hold(fake.console.agent.byAgentId.composer.callAgents.references.get)

  await renderDetail()

  await skillsHold.arrived
  await referencesHold.arrived

  await expect
    .element(page.getByText('agentV2.agentDetail.configure.skills.empty.title'))
    .not.toBeInTheDocument()
  await expect
    .element(page.getByText('agentV2.agentDetail.configure.callAgents.unknownAgent'))
    .not.toBeInTheDocument()
  await expect
    .element(page.getByRole('button', { name: /agentDetail\.configure\.callAgents\.remove/ }))
    .not.toBeInTheDocument()
  // External target loading row must not expose an unnamed focusable DialogTrigger button.
  const callAgentRows = document.querySelectorAll('li.group\\/call-agent')
  expect(callAgentRows).toHaveLength(2)
  for (const row of callAgentRows) {
    expect(row.querySelector('button')).toBeNull()
  }

  skillsHold.release()
  referencesHold.release()

  await expect.element(page.getByText('Market Brief')).toBeVisible()
  await expect.element(page.getByText('Financial Reviewer')).toBeVisible()
  await expect.element(page.getByText('Partner Bot')).toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: /^Partner Bot/ })).toBeInTheDocument()
})
