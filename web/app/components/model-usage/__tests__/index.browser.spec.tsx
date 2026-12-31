import type { consoleClient } from '@/service/console'
import { describe, expect, it } from 'vite-plus/test'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import ModelUsagePage from '../index'

type ListModelUsages = typeof consoleClient.workspaces.current.modelUsages.get
type ListModelUsageReferences = typeof consoleClient.workspaces.current.modelUsages.references.get

const summary: Awaited<ReturnType<ListModelUsages>>['data'][number] = {
  provider: 'langgenius/openai/openai',
  model: 'gpt-4o',
  model_type: 'llm',
  mode: 'chat',
  app_count: 1,
  unpublished_app_count: 0,
  published_app_count: 1,
}

const reference: Awaited<ReturnType<ListModelUsageReferences>>['data'][number] = {
  app_id: 'app-1',
  app_name: 'Support bot',
  app_mode: 'workflow',
  icon_type: 'emoji',
  icon: 'robot',
  icon_background: '#ffffff',
  published: true,
  node_id: 'node-1',
  node_title: 'Summarise',
  node_type: 'llm',
  kind: 'llm',
  dynamic: false,
}

const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        modelUsages: {
          get: () => ({ data: [summary] }),
          references: {
            get: () => ({ data: [reference], page: 1, limit: 20, total: 1, has_more: false }),
          },
        },
      },
    },
  },
}))

describe('ModelUsagePage', () => {
  it('opens the workflow that uses the selected model', async () => {
    const { NavigationProvider } = createTestNavigation({ url: '/apps/model-usage' })
    const { wrapper: ConsoleProvider } = createConsoleQueryWrapper()
    await render(
      <ConsoleProvider>
        {/* The console layout owns the full-height flex column this page fills. */}
        <div className="flex h-dvh flex-col">
          <ModelUsagePage />
        </div>
      </ConsoleProvider>,
      { wrapper: NavigationProvider },
    )

    const modelButton = page.getByRole('button', { name: /gpt-4o/ })
    await expect.element(modelButton).toBeVisible()
    await modelButton.click()

    const workflowLink = page.getByRole('link', { name: /Support bot/ })
    await expect.element(workflowLink).toHaveAttribute('href', '/app/app-1/workflow')
    expect(fake.console.workspaces.current.modelUsages.references.get).toHaveBeenCalledWith(
      expect.objectContaining({
        query: expect.objectContaining({
          provider: 'langgenius/openai/openai',
          model: 'gpt-4o',
        }),
      }),
    )
  })
})
