import type { consoleClient } from '@/service/console'
import { beforeEach, describe, expect, it } from 'vite-plus/test'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import KnowledgeModelUsagePage from '../index'

type ListKnowledgeModelUsages = typeof consoleClient.workspaces.current.knowledgeModelUsages.get
type ListKnowledgeModelUsageReferences =
  typeof consoleClient.workspaces.current.knowledgeModelUsages.references.get

const summary: Awaited<ReturnType<ListKnowledgeModelUsages>>['data'][number] = {
  provider: 'langgenius/openai/openai',
  model: 'text-embedding-3-small',
  model_type: 'text-embedding',
  dataset_count: 2,
}

const reference: Awaited<ReturnType<ListKnowledgeModelUsageReferences>>['data'][number] = {
  dataset_id: 'dataset-1',
  dataset_name: 'Support docs',
  icon_type: 'emoji',
  icon: '📚',
  icon_background: '#FFEAD5',
  icon_url: null,
  provider: 'langgenius/openai/openai',
  model: 'text-embedding-3-small',
  model_type: 'text-embedding',
}

let summaries: (typeof summary)[] = []

const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        knowledgeModelUsages: {
          get: () => ({ data: summaries }),
          references: {
            get: () => ({ data: [reference], page: 1, limit: 20, total: 1, has_more: false }),
          },
        },
      },
    },
  },
}))

beforeEach(() => {
  summaries = [summary]
})

describe('KnowledgeModelUsagePage', () => {
  it('opens the knowledge base that selects the selected model', async () => {
    const { NavigationProvider } = createTestNavigation({ url: '/datasets/model-usage' })
    const { wrapper: ConsoleProvider } = createConsoleQueryWrapper()
    await render(
      <ConsoleProvider>
        {/* The common layout owns the full-height flex column this page fills. */}
        <div className="flex h-dvh flex-col">
          <KnowledgeModelUsagePage />
        </div>
      </ConsoleProvider>,
      { wrapper: NavigationProvider },
    )

    const modelButton = page.getByRole('button', { name: /text-embedding-3-small/ })
    await expect.element(modelButton).toBeVisible()
    await modelButton.click()

    const datasetLink = page.getByRole('link', { name: /Support docs/ })
    await expect.element(datasetLink).toHaveAttribute('href', '/datasets/dataset-1/settings')
    expect(
      fake.console.workspaces.current.knowledgeModelUsages.references.get,
    ).toHaveBeenCalledWith(
      expect.objectContaining({
        query: expect.objectContaining({
          provider: 'langgenius/openai/openai',
          model: 'text-embedding-3-small',
          model_type: 'text-embedding',
        }),
      }),
    )
  })

  it('refetches the inventory when the page reopens after a model change', async () => {
    const { NavigationProvider } = createTestNavigation({ url: '/datasets/model-usage' })
    const { wrapper: ConsoleProvider } = createConsoleQueryWrapper()
    const view = await render(
      <ConsoleProvider>
        <div className="flex h-dvh flex-col">
          <KnowledgeModelUsagePage />
        </div>
      </ConsoleProvider>,
      { wrapper: NavigationProvider },
    )
    await expect.element(page.getByRole('button', { name: /text-embedding-3-small/ })).toBeVisible()

    summaries = [
      {
        provider: 'langgenius/siliconflow/siliconflow',
        model: 'BAAI/bge-large-zh',
        model_type: 'text-embedding',
        dataset_count: 1,
      },
    ]
    await view.unmount()
    await render(
      <ConsoleProvider>
        <div className="flex h-dvh flex-col">
          <KnowledgeModelUsagePage />
        </div>
      </ConsoleProvider>,
      { wrapper: NavigationProvider },
    )

    await expect.element(page.getByRole('button', { name: /BAAI\/bge-large-zh/ })).toBeVisible()
    await expect
      .element(page.getByRole('button', { name: /text-embedding-3-small/ }))
      .not.toBeInTheDocument()
  })
})
