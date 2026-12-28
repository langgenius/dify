import {
  zApiProviderDetailResponse,
  zWorkflowToolDetailResponse,
} from '@dify/contracts/api/console/workspaces/zod.gen'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import { hold, setupFakeApi } from '@/test/fake-api'
import { selectToolProvider } from '../../utils/query-select'
import ProviderDetail from '../detail'

const icon = { content: '🔧', background: '#fff' }
const workflowDetail = zWorkflowToolDetailResponse.parse({
  workflow_app_id: 'workflow-app',
  workflow_tool_id: 'workflow-id',
  name: 'search_workflow',
  label: 'Workflow Tool',
  description: '',
  icon,
  synced: true,
  parameters: [],
  tool: {
    name: 'search',
    author: 'Team',
    label: { en_US: 'Search' },
    description: { en_US: 'Search documents' },
    parameters: [],
  },
})
const customDetail = zApiProviderDetailResponse.parse({
  credentials: { auth_type: 'none' },
  icon,
  schema: '{}',
  schema_type: 'openapi',
  tools: [],
})
const provider = (type: 'api' | 'workflow') =>
  selectToolProvider(
    createToolProviderFixture({ id: `${type}-id`, name: type, type, label: { en_US: type } }),
  )

const fake = setupFakeApi({
  console: {
    workspaces: {
      current: {
        toolProvider: {
          api: {
            tools: { get: () => [] },
            get: { get: () => customDetail },
            update: { post: () => ({ result: 'success' }) },
          },
          workflow: {
            get: { get: () => workflowDetail },
            update: { post: () => ({ result: 'success' }) },
          },
        },
      },
    },
  },
})

const editButton = () => page.getByRole('button', { name: 'tools.createTool.editAction' })

async function openEditor(type: 'api' | 'workflow', title: string) {
  const { wrapper: Wrapper } = createConsoleQueryWrapper({
    queryClient: createConsoleQueryClient({ invalidation: createMutationInvalidation() }),
    workspacePermissionKeys: ['tool.manage'],
  })
  await render(
    <Wrapper>
      <ProviderDetail collection={provider(type)} onHide={vi.fn()} />
    </Wrapper>,
  )
  await editButton().click()
  return page.getByRole('dialog', { name: title })
}

it('returns focus to Edit after a custom tool is saved, while its actions reload', async () => {
  const editor = await openEditor('api', 'tools.createTool.editTitle')
  const save = editor.getByRole('button', { name: 'common.operation.save' })
  await expect.element(save).toBeVisible()
  const { api } = fake.console.workspaces.current.toolProvider
  const pending = hold(api.update.post)
  await save.click()
  await pending.arrived
  await expect.element(save).toHaveAttribute('aria-disabled', 'true')
  const reload = hold(api.tools.get)
  pending.release()
  await expect.element(editor).not.toBeInTheDocument()
  await reload.arrived
  await expect.element(editButton()).toHaveFocus()
  reload.release()
})

it('returns focus to Edit after a workflow tool is saved', async () => {
  const editor = await openEditor('workflow', 'navigation.common.workflowAsTool')
  await editor.getByRole('button', { name: 'common.operation.save' }).click()
  await page
    .getByRole('dialog', { name: 'tools.createTool.confirmTitle' })
    .getByRole('button', { name: 'common.operation.confirm' })
    .click()
  await expect.element(editor).not.toBeInTheDocument()
  await expect.element(editButton()).toHaveFocus()
})
