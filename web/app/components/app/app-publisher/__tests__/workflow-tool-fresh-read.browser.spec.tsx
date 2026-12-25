import type { consoleClient } from '@/service/console'
import { consoleQuery } from '@/service/console'
import { appWorkflowQueryOptions } from '@/service/workflow-queries'
import { createConsoleQueryWrapper, seedAppDetail } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { installFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createWorkflowResponseFixture } from '@/test/fixtures/workflow-response'
import { render } from '@/test/render-with-router'
import { AppPublisher } from '../index'

type ToolDetail = Awaited<
  ReturnType<typeof consoleClient.workspaces.current.toolProvider.workflow.get.get>
>
const createToolDetail = (label: string): ToolDetail => ({
  workflow_app_id: 'app-1',
  workflow_app_status: 'normal',
  workflow_tool_id: 'tool-1',
  description: '',
  icon: { content: '🔧', background: '#ffffff' },
  label,
  name: 'workflow_tool',
  parameters: [],
  synced: true,
  tool: {
    author: 'author',
    name: 'workflow_tool',
    label: { en_US: label },
    description: { en_US: '' },
    parameters: [],
  },
})

it('configures the tool from a read made after opening, not from one already under way', async () => {
  const earlier = createDeferred<ToolDetail>()
  const readDetail = vi.fn(async () => createToolDetail('Renamed elsewhere'))
  readDetail.mockReturnValueOnce(earlier.promise)
  onTestFinished(
    installFakeApi({
      console: {
        workspaces: { current: { toolProvider: { workflow: { get: { get: readDetail } } } } },
      },
    }),
  )
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    workspacePermissionKeys: ['tool.manage'],
  })
  seedAppDetail(
    queryClient,
    createAppDetailFixture({ id: 'app-1', mode: 'workflow', permission_keys: [] }),
  )
  queryClient.setQueryData(
    appWorkflowQueryOptions('app-1').queryKey,
    createWorkflowResponseFixture(),
  )
  queryClient.setQueryData(
    consoleQuery.workspaces.current.toolProvider.workflow.get.get.queryKey({
      input: { query: { workflow_app_id: 'app-1' } },
    }),
    createToolDetail('Before the rename'),
  )
  const screen = await render(
    <Providers>
      <AppPublisher appId="app-1" publishedAt={1_700_000_000_000} toolPublished />
    </Providers>,
  )
  await screen.getByRole('button', { name: 'workflow.common.publish' }).click()
  const configure = screen.getByRole('button', { name: 'workflow.common.configure' })
  await expect.element(configure).toBeEnabled()
  void queryClient.refetchQueries({
    queryKey: consoleQuery.workspaces.current.toolProvider.workflow.get.get.key(),
  })
  await expect.poll(() => readDetail.mock.calls.length).toBe(1)
  await configure.click()
  earlier.resolve(createToolDetail('Before the rename'))

  const editor = screen.getByRole('dialog', { name: 'navigation.common.workflowAsTool' })
  await expect
    .element(editor.getByRole('textbox', { name: /^tools.createTool.name\b/ }))
    .toHaveValue('Renamed elsewhere')
})
