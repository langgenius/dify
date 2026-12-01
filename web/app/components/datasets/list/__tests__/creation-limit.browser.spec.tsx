import { render } from 'vitest-browser-react'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { createTestNavigation } from '@/test/next-navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import List from '../index'

// boundary: Exercise the real storage limit independently of the local downgrade preview.
vi.mock(import('@/features/subscription-downgrade/preview-config'), async (importOriginal) => {
  const actual = await importOriginal()
  return {
    ...actual,
    subscriptionDowngradePreview: { ...actual.subscriptionDowngradePreview, enabled: false },
  }
})

setupFakeApi({
  console: {
    datasets: {
      get: () => ({
        data: [createDatasetFixture()],
        page: 1,
        total: 1,
        limit: 30,
        has_more: false,
      }),
      apiBaseInfo: { get: () => ({ api_base_url: 'https://api.example.test' }) },
    },
    tags: { get: () => [] },
    workspaces: { current: { members: { get: () => ({ accounts: [] }) } } },
  },
})

it.each([true, false])(
  'opens the storage limit from Create with external connection permission %s',
  async (canConnect) => {
    const { wrapper: ConsoleProvider, queryClient } = createConsoleQueryWrapper({
      currentWorkspace: { role: 'owner' },
      features: { enable_knowledge_fs: false },
      systemFeatures: { deployment_edition: 'CLOUD' },
      workspacePermissionKeys: canConnect
        ? ['dataset.create_and_management', 'dataset.external.connect']
        : ['dataset.create_and_management'],
    })
    queryClient.setQueryData(consoleQuery.features.vectorSpace.get.queryKey(), {
      size: 50,
      limit: 50,
      usage_unknown: false,
    })
    const { NavigationProvider } = createTestNavigation({ url: '/datasets' })
    const { wrapper: UrlState } = createNuqsTestWrapper()
    const screen = await render(
      <ConsoleProvider>
        <UrlState>
          <List />
        </UrlState>
      </ConsoleProvider>,
      { wrapper: NavigationProvider },
    )
    await expect.element(screen.getByRole('link', { name: 'Test Dataset' })).toBeVisible()

    const create = screen.getByRole('button', { name: 'common.operation.create' })
    await create.click()

    const dialog = screen.getByRole('dialog', { name: 'billing.vectorSpace.createLimitTitle' })
    await expect.element(dialog).toBeVisible()
    await expect.element(screen.getByRole('menu', { includeHidden: true })).not.toBeInTheDocument()

    await dialog.getByRole('button', { name: 'common.operation.cancel' }).click()
    await expect.element(dialog).not.toBeInTheDocument()
    await expect.element(create).toHaveFocus()
    const connect = screen.getByRole('link', { name: 'dataset.connectDataset' })
    if (canConnect) await expect.element(connect).toHaveAttribute('href', '/datasets/connect')
    else await expect.element(connect).not.toBeInTheDocument()
  },
)
