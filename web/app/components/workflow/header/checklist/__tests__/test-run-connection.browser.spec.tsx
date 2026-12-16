import { TooltipProvider } from '@langgenius/dify-ui/tooltip'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { page } from 'vite-plus/test/browser'
import { CollectionType } from '@/app/components/tools/types'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { consoleQuery } from '@/service/console'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import { seedToolProviders } from '@/test/console/tool-providers'
import { setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import { Workflow } from '../../..'
import { createEdge, createNode, createStartNode } from '../../../__tests__/fixtures'
import { renderWorkflowBrowserComponent } from '../../../__tests__/workflow-browser-test-env'
import DatasetsDetailProvider from '../../../datasets-detail-store/provider'
import Panel from '../../../panel'
import { BlockEnum } from '../../../types'
import WorkflowChecklist from '../index'

setupFakeApi({
  console: {
    apps: {
      byAppId: {
        workflows: { draft: { variables: { get: () => ({ items: [], total: 0 }) } } },
      },
    },
    workspaces: {
      current: {
        toolProvider: {
          builtin: {
            byProvider: {
              credential: {
                info: {
                  get: () => ({
                    credentials: [
                      {
                        id: 'test-key',
                        name: 'Studio key',
                        provider: 'github',
                        credential_type: 'api-key',
                      },
                    ],
                    supported_credential_types: ['api-key'],
                  }),
                },
                schema: { byCredentialType: { get: () => [] } },
              },
            },
          },
        },
      },
    },
  },
})

// spec: credential-management/workflow-checklist-identifies-missing-test-run-connections
it('opens settings on the authorization source and clears the prompt after a test connection is selected', async () => {
  await page.viewport(1400, 900)
  const { NavigationProvider } = createTestNavigation({ url: `/app/${TEST_APP_ID}/workflow` })
  const { queryClient } = createConsoleQueryWrapper({
    appDslVersion: '0.6.0',
    workspacePermissionKeys: ['credential.use'],
    features: { end_user_auth_enabled: true },
  })
  queryClient.setQueryData(consoleQuery.workspaces.current.agentProviders.get.queryKey(), [])
  const start = createStartNode({ data: { variables: [] } })
  const tool = {
    type: BlockEnum.Tool,
    provider_type: CollectionType.builtIn,
    provider_id: 'github',
    provider_name: 'github',
    tool_name: 'search',
    tool_label: 'Search',
    tool_parameters: {},
    tool_configurations: {},
  } as const
  const source = createNode({
    id: 'source',
    data: {
      ...tool,
      title: 'Search repositories',
      credential_source: 'end_user',
      end_user_auth: { allowed_credential_types: ['api-key'], purpose: 'Search repositories' },
    },
  })
  const consumer = createNode({
    data: { ...tool, credential_source: 'reuse_node', reuse_node_id: source.id },
  })
  const nodes = [start, source, consumer]
  const edges = [
    createEdge({ source: start.id, target: source.id }),
    createEdge({ source: source.id, target: consumer.id }),
  ]
  const screen = await renderWorkflowBrowserComponent(
    <NavigationProvider>
      <NuqsTestingAdapter>
        <TooltipProvider>
          <EventEmitterContextProvider>
            <div className="h-screen w-screen">
              <DatasetsDetailProvider nodes={nodes}>
                <WorkflowChecklist disabled={false} />
                <Workflow nodes={nodes} edges={edges} sidePanel={<Panel />} />
              </DatasetsDetailProvider>
            </div>
          </EventEmitterContextProvider>
        </TooltipProvider>
      </NuqsTestingAdapter>
    </NavigationProvider>,
    {
      resource: { kind: 'app', appId: TEST_APP_ID, mode: 'workflow' },
      historyStore: { nodes, edges },
      queryClient,
    },
  )
  seedToolProviders(queryClient, {
    builtInTools: [createToolProviderFixture({ id: 'github', name: 'github', allow_delete: true })],
  })
  await screen.getByRole('button', { name: 'workflow.panel.checklist 1' }).click()
  const checklist = screen.getByRole('dialog', { name: 'workflow.panel.checklist(1)' })
  await expect.element(checklist.getByText('Search repositories')).toBeVisible()
  await expect
    .element(checklist.getByText('workflow.panel.checklistDescription'))
    .not.toBeInTheDocument()
  await checklist
    .getByRole('button', { name: /workflow\.errorMsg\.configureTestRunConnection/ })
    .click()
  const panel = screen.getByRole('region', { name: 'Search repositories workflow.panel.nodePanel' })
  const description = panel.getByRole('textbox', {
    name: 'plugin.auth.appUser.connectionDescription',
  })
  await description.fill('')
  await screen.getByRole('button', { name: 'workflow.panel.checklist 1' }).click()
  await expect.element(checklist.getByText('plugin.auth.appUser.descriptionRequired')).toBeVisible()
  await checklist
    .getByRole('button', { name: /workflow\.errorMsg\.configureTestRunConnection/ })
    .click()
  await description.fill('Search repositories')
  await panel.getByRole('button', { name: 'plugin.auth.appUser.testConnectionPlaceholder' }).click()
  await screen.getByRole('button', { name: /^Studio key/ }).click()
  await screen.getByRole('button', { name: 'workflow.panel.checklist' }).click()
  await expect.element(screen.getByText('workflow.panel.checklistResolved')).toBeVisible()
})
