import type { consoleClient } from '@/service/console'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { setupFakeApi } from '@/test/fake-api'
import { ResourcePicker } from '../picker'

type Space = Awaited<ReturnType<typeof consoleClient.knowledgeFs.spaces.get>>['data'][number]
const space = (id: string): Space => ({
  control_space_id: id,
  knowledge_space_id: id,
  owner_account_id: 'owner',
  state: 'active',
  technical_status: 'available',
  visibility: 'only_me',
  linked_apps: 0,
  created_at: '2026-12-02T00:00:00Z',
  updated_at: '2026-12-02T00:00:00Z',
  resource_version: 1,
  permission_keys: ['knowledge_space_read', 'knowledge_space_query'],
  technical_summary: { name: id, slug: id, knowledge_space_id: id, revision: 1, document_count: 1 },
})
setupFakeApi(() => ({
  console: {
    knowledgeFs: {
      spaces: {
        get: () => ({
          page: 1,
          limit: 50,
          has_more: false,
          data: [space('Recommended'), space('Manual')],
        }),
      },
    },
  },
}))
it('lets the user replace the recommended knowledge base while preserving the selected model', async () => {
  const { queryClient } = createConsoleQueryWrapper({ features: { enable_knowledge_fs: true } })
  const change = vi.fn()
  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <ResourcePicker
        busy={false}
        onActionPayloadChange={change}
        item={{
          kind: 'resource_select',
          seq: 1,
          at_version: 1,
          payload: {
            recommended: [
              { id: 'model', label: 'Model', kind: 'model', meta: '', readiness: 'ready' },
              {
                id: 'knowledge-fs:Recommended',
                label: 'Recommended',
                kind: 'knowledge',
                meta: '',
                readiness: 'ready',
              },
            ],
          },
        }}
      />
    </QueryClientTestProvider>,
  )
  await screen.getByRole('button', { name: /knowledgeSpaces/ }).click()
  const dialog = screen.getByRole('dialog')
  await dialog.getByRole('checkbox', { name: /Recommended/ }).click()
  await dialog.getByRole('checkbox', { name: /Manual/ }).click()
  await dialog.getByRole('button', { name: 'common.operation.add', exact: true }).click()
  expect(change).toHaveBeenLastCalledWith('confirm_resources', {
    resource_ids: ['model', 'knowledge-fs:Manual'],
    resource_labels: { 'knowledge-fs:Manual': 'Manual' },
  })
  await expect.element(screen.getByRole('checkbox', { name: 'Manual' })).toBeChecked()
})
