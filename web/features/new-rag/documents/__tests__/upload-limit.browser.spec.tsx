import { render } from 'vitest-browser-react'
import { dropFixtureFile } from '@/test/browser-file-drag'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { installFakeApi } from '@/test/fake-api'
import { KnowledgeSpaceTestProvider } from '@/test/knowledge-space'
import { createTestNavigation } from '@/test/next-navigation'
import { QueryTestingAdapter } from '@/test/query-state-testing-adapter'
import { DocumentResultsSurface } from '../results/surface'
import { DocumentsStateBoundary } from '../state/boundary'

it.each([true, false])(
  'uses the Cloud document quota and real upgrade permission %s',
  async (canUpgrade) => {
    onTestFinished(
      installFakeApi({
        console: {
          features: { vectorSpace: { get: () => ({ size: 0, limit: 50 }) } },
          knowledgeFs: {
            spaces: {
              byControlSpaceId: {
                logicalDocuments: { get: () => ({ data: [], next_cursor: null }) },
                sources: { get: () => ({ data: [], next_cursor: null }) },
                backgroundTasks: { get: () => ({ data: [], next_cursor: null }) },
                settings: {
                  get: () => ({
                    active_profile_available: true,
                    active_profile_revisions: { embedding: 1, retrieval: 1 },
                    capabilities: {
                      deep: true,
                      index: true,
                      ingest: true,
                      query: true,
                      research: true,
                      source_sync: true,
                    },
                    configuration_state: 'active',
                    embedding: null,
                    issues: [],
                    retrieval: null,
                    revision: 1,
                  }),
                },
              },
            },
          },
        },
      }),
    )
    const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper({
      currentWorkspace: { role: canUpgrade ? 'owner' : 'normal' },
      systemFeatures: { deployment_edition: 'CLOUD' },
      features: { enable_knowledge_fs: true, documents_upload_quota: { size: 10, limit: 10 } },
      knowledgeFsFeatures: { upload_enabled: true },
    })
    onTestFinished(() => queryClient.clear())
    const { NavigationProvider } = createTestNavigation({
      url: '/datasets/new/space-1/documents',
    })
    const screen = await render(
      <NavigationProvider>
        <QueryProvider>
          <QueryTestingAdapter searchParams="?upload=1">
            <KnowledgeSpaceTestProvider>
              <DocumentsStateBoundary knowledgeSpaceId="space-1">
                <DocumentResultsSurface />
              </DocumentsStateBoundary>
            </KnowledgeSpaceTestProvider>
          </QueryTestingAdapter>
        </QueryProvider>
      </NavigationProvider>,
    )

    const heading = screen.getByRole('heading', { name: 'knowledgeSpace.documents', exact: true })
    const form = screen.getByRole('form', { name: 'knowledgeSpace.addDocument' })
    await expect.element(heading).toBeVisible()
    await expect.element(form).not.toBeInTheDocument()
    await dropFixtureFile(heading, 'test/fixtures/media/preview.gif')
    await expect.element(form).not.toBeInTheDocument()

    await screen.getByRole('button', { name: 'knowledgeSpace.addDocument' }).click()
    const dialog = screen.getByRole('dialog', { name: 'billing.vectorSpace.documentLimitTitle' })
    const upgrade = dialog.getByRole('button', { name: 'billing.upgradeBtn.plan' })
    await expect.element(dialog).toBeVisible()
    await expect.element(upgrade).toHaveLength(canUpgrade ? 1 : 0)
    await expect
      .element(dialog)
      .toHaveAccessibleDescription(
        canUpgrade
          ? 'billing.vectorSpace.documentLimitDescription'
          : 'billing.planLimit.contactWorkspaceAdmin',
      )
  },
)
