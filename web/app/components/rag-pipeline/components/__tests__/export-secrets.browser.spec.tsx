import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { page, userEvent } from 'vite-plus/test/browser'
import WorkflowWithDefaultContext from '@/app/components/workflow'
import { createNode } from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowBrowserComponent } from '@/app/components/workflow/__tests__/workflow-browser-test-env'
import codeNodeDefault from '@/app/components/workflow/nodes/code/default'
import { AppToaster } from '@/app/notifications/app-toaster'
import DatasetDetailContext from '@/context/dataset-detail'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { TEST_DATASET_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { captureDownloads } from '@/test/download'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { createWorkflowResponseFixture } from '@/test/fixtures/workflow-response'
import { createTestNavigation } from '@/test/next-navigation'
import { DatasetACLPermission } from '@/utils/permission'
import { createRagPipelineSliceSlice } from '../../store'
import RagPipelineMain from '../rag-pipeline-main'

const pipelineId = '019a0000-0000-7000-8000-000000000002'
const DatasetDetailProvider = DatasetDetailContext.Provider

const secret = {
  id: 'env-1',
  name: 'API_KEY',
  value: 'masked',
  value_type: 'secret',
  description: '',
}
let environmentVariables = [secret]

const fake = setupFakeApi({
  console: {
    rag: {
      pipelines: {
        imports: {
          post: () => ({
            id: 'import-1',
            status: 'pending',
            pipeline_id: pipelineId,
            dataset_id: null,
            imported_dsl_version: '9.0.0',
            current_dsl_version: '0.1.0',
            error: '',
          }),
        },
        byPipelineId: {
          exports: { get: () => ({ data: 'kind: rag_pipeline' }) },
          workflows: {
            draft: {
              get: () =>
                createWorkflowResponseFixture({ environment_variables: environmentVariables }),
              post: () => ({ result: 'success', hash: 'saved-hash', updated_at: 2 }),
              variables: { get: () => ({ items: [], total: 0 }) },
            },
            publish: { get: () => createWorkflowResponseFixture() },
          },
        },
      },
    },
    workspaces: { current: { agentProviders: { get: () => [] } } },
  },
})
const exportRequest = () => fake.console.rag.pipelines.byPipelineId.exports.get

beforeEach(() => {
  environmentVariables = [secret]
})
afterEach(() => vi.restoreAllMocks())

async function renderPipeline({ importing }: { importing: boolean }) {
  const nodes = [
    createNode({
      id: 'code',
      data: { ...codeNodeDefault.defaultValue, title: 'Transform documents' },
    }),
  ]
  const { queryClient } = createConsoleQueryWrapper({ appDslVersion: '0.6.0' })
  const dataset = createDatasetFixture({
    pipeline_id: pipelineId,
    permission_keys: Object.values(DatasetACLPermission),
  })
  const { NavigationProvider } = createTestNavigation({
    url: `/datasets/${TEST_DATASET_ID}/pipeline`,
    params: { datasetId: TEST_DATASET_ID },
  })
  await page.viewport(1400, 900)
  await renderWorkflowBrowserComponent(
    <NavigationProvider>
      <NuqsTestingAdapter>
        <DatasetDetailProvider value={{ dataset }}>
          <EventEmitterContextProvider>
            <div className="relative isolate h-dvh w-dvw">
              <WorkflowWithDefaultContext nodes={nodes} edges={[]}>
                <RagPipelineMain nodes={nodes} edges={[]} viewport={{ x: 0, y: 0, zoom: 1 }} />
              </WorkflowWithDefaultContext>
            </div>
            <AppToaster />
          </EventEmitterContextProvider>
        </DatasetDetailProvider>
      </NuqsTestingAdapter>
    </NavigationProvider>,
    {
      queryClient,
      resource: { kind: 'knowledge-pipeline', pipelineId },
      injectWorkflowStoreSliceFn: createRagPipelineSliceSlice,
      initialStoreState: {
        isWorkflowDataLoaded: true,
        knowledgeName: 'Documentation',
      },
    },
  )
  if (importing) {
    await page
      .elementLocator(document.querySelector('.react-flow__pane')!)
      .click({ button: 'right' })
    await page.getByRole('menuitem', { name: 'app.importApp' }).click()
  }
  return { downloads: captureDownloads() }
}

const importDialog = () => page.getByRole('dialog', { name: 'workflow.common.importDSL' })
const backupButton = () =>
  importDialog().getByRole('button', { name: 'workflow.common.backupCurrentDraft' })
const confirmation = () => page.getByRole('alertdialog', { name: 'workflow.env.export.title' })
const openBackdrops = () => document.querySelectorAll('[role="presentation"][data-open]')

it('confirms the backup of a draft with secrets inside the import dialog and keeps the import session', async () => {
  const { downloads } = await renderPipeline({ importing: true })
  await expect.element(importDialog()).toBeVisible()
  await userEvent.upload(
    document.querySelector<HTMLInputElement>('input[type="file"]')!,
    new File(['kind: rag_pipeline'], 'updated.pipeline', { type: 'text/yaml' }),
  )
  await expect.element(importDialog().getByText('updated.pipeline')).toBeVisible()

  await backupButton().click()
  await expect.element(confirmation()).toBeVisible()
  expect(openBackdrops()).toHaveLength(1)

  await userEvent.keyboard('{Escape}')
  await expect.element(confirmation()).not.toBeInTheDocument()
  await expect.element(backupButton()).toHaveFocus()
  await expect.element(importDialog().getByText('updated.pipeline')).toBeVisible()

  await backupButton().click()
  await confirmation().getByRole('button', { name: 'common.operation.cancel' }).click()
  await expect.element(confirmation()).not.toBeInTheDocument()
  await expect.element(backupButton()).toHaveFocus()

  const pending = hold(exportRequest())
  await backupButton().click()
  await confirmation().getByRole('button', { name: 'workflow.env.export.ignore' }).click()
  await pending.arrived
  const submit = confirmation().getByRole('button', { name: 'common.operation.exporting' })
  await expect.element(submit).toHaveAttribute('aria-disabled', 'true')
  await userEvent.keyboard('{Enter}')
  await userEvent.keyboard('{Escape}')
  await expect.element(confirmation()).toBeVisible()
  await expect
    .element(confirmation().getByRole('button', { name: 'common.operation.cancel' }))
    .toBeDisabled()
  expect(exportRequest()).toHaveBeenCalledOnce()

  pending.reject(apiError({ status: 500, message: 'Export failed' }))
  await expect.element(page.getByText('app.exportFailed')).toBeVisible()
  await confirmation().getByRole('button', { name: 'workflow.env.export.ignore' }).click()
  await expect.element(confirmation()).not.toBeInTheDocument()
  expect(exportRequest()).toHaveBeenCalledTimes(2)
  expect(exportRequest()).toHaveBeenLastCalledWith(
    expect.objectContaining({ query: expect.objectContaining({ include_secret: 'false' }) }),
  )
  expect(downloads).toHaveLength(1)
  await expect.element(importDialog()).toBeVisible()
  await expect.element(importDialog().getByText('updated.pipeline')).toBeVisible()
})

it('confirms the backup on its own when the import dialog closes during the secret check', async () => {
  const { downloads } = await renderPipeline({ importing: true })
  await expect.element(importDialog()).toBeVisible()
  const pending = hold(fake.console.rag.pipelines.byPipelineId.workflows.draft.get)
  await backupButton().click()
  await pending.arrived
  await userEvent.keyboard('{Escape}')
  await expect.element(importDialog()).not.toBeInTheDocument()

  pending.release()
  await expect.element(confirmation()).toBeVisible()
  await confirmation().getByRole('button', { name: 'workflow.env.export.ignore' }).click()
  await expect.element(confirmation()).not.toBeInTheDocument()
  expect(downloads).toHaveLength(1)
})

it('downloads a backup without confirmation when the draft has no secrets', async () => {
  environmentVariables = []
  const { downloads } = await renderPipeline({ importing: true })
  await backupButton().click()
  await expect.poll(() => downloads).toHaveLength(1)
  await expect.element(confirmation()).not.toBeInTheDocument()
  await expect.element(importDialog()).toBeVisible()
})

it('confirms the export of a draft with secrets from the canvas menu without the import dialog', async () => {
  const { downloads } = await renderPipeline({ importing: false })
  await page.elementLocator(document.querySelector('.react-flow__pane')!).click({ button: 'right' })
  await page.getByRole('menuitem', { name: 'app.exportApp' }).click()
  await expect.element(confirmation()).toBeVisible()
  await expect.element(importDialog()).not.toBeInTheDocument()
  await confirmation().getByRole('checkbox').click()
  await confirmation().getByRole('button', { name: 'workflow.env.export.export' }).click()
  await expect.element(confirmation()).not.toBeInTheDocument()
  expect(downloads).toHaveLength(1)
  expect(exportRequest()).toHaveBeenLastCalledWith(
    expect.objectContaining({ query: expect.objectContaining({ include_secret: 'true' }) }),
  )
})

it('still confirms an export after a version-mismatched import is cancelled', async () => {
  await renderPipeline({ importing: true })
  await userEvent.upload(
    document.querySelector<HTMLInputElement>('input[type="file"]')!,
    new File(['kind: rag_pipeline'], 'updated.pipeline', { type: 'text/yaml' }),
  )
  await importDialog().getByRole('button', { name: 'workflow.common.overwriteAndImport' }).click()
  const mismatch = page.getByRole('alertdialog', { name: 'app.newApp.appCreateDSLErrorTitle' })
  await mismatch.getByRole('button', { name: /cancel/i }).click()
  await expect.element(mismatch).not.toBeInTheDocument()

  await page.elementLocator(document.querySelector('.react-flow__pane')!).click({ button: 'right' })
  await page.getByRole('menuitem', { name: 'app.exportApp' }).click()
  await expect.element(confirmation()).toBeVisible()
})
