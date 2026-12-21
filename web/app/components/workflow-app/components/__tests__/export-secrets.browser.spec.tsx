import type { InjectWorkflowStoreSliceFn } from '@/app/components/workflow/store/workflow'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { page, userEvent } from 'vite-plus/test/browser'
import { FeaturesProvider } from '@/app/components/base/features/context'
import WorkflowWithDefaultContext from '@/app/components/workflow'
import { createStartNode } from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowBrowserComponent } from '@/app/components/workflow/__tests__/workflow-browser-test-env'
import { AppToaster } from '@/app/notifications/app-toaster'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper, seedAppDetail } from '@/test/console/query-data'
import { captureDownloads } from '@/test/download'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createWorkflowResponseFixture } from '@/test/fixtures/workflow-response'
import { createTestNavigation } from '@/test/next-navigation'
import { AppACLPermission } from '@/utils/permission'
import { createWorkflowSlice } from '../../store/workflow/workflow-slice'
import WorkflowMain from '../workflow-main'

const secret = {
  id: 'env-1',
  name: 'API_KEY',
  value: 'masked',
  value_type: 'secret',
  type: 'secret',
  selector: ['env', 'API_KEY'],
  editable: true,
  edited: false,
  visible: true,
}
let environmentVariables = [secret]

const fake = setupFakeApi({
  console: {
    apps: {
      byAppId: {
        export: { get: () => ({ data: 'kind: app' }) },
        workflows: {
          draft: {
            post: () => ({ result: 'success', hash: 'saved-hash', updated_at: 2 }),
            environmentVariables: { get: () => ({ items: environmentVariables }) },
            conversationVariables: { get: () => ({ items: [] }) },
            systemVariables: { get: () => ({ items: [] }) },
            variables: { get: () => ({ items: [], total: 0 }) },
          },
          publish: { get: () => createWorkflowResponseFixture() },
        },
      },
    },
    enterprise: {
      appDeploy: { deploymentService: { listAppEnvironments: () => ({ data: [] }) } },
    },
    workspaces: { current: { agentProviders: { get: () => [] } } },
  },
})
const exportRequest = () => fake.console.apps.byAppId.export.get

beforeEach(() => {
  environmentVariables = [secret]
})
afterEach(() => vi.restoreAllMocks())

async function renderWorkflow({ importing }: { importing: boolean }) {
  const nodes = [createStartNode({ id: 'start', data: { title: 'Entry', variables: [] } })]
  const { queryClient } = createConsoleQueryWrapper({
    appDslVersion: '0.6.0',
    systemFeatures: { enable_marketplace: false },
  })
  seedAppDetail(
    queryClient,
    createAppDetailFixture({
      id: TEST_APP_ID,
      name: 'Workflow app',
      mode: 'workflow',
      permission_keys: Object.values(AppACLPermission),
    }),
  )
  const { NavigationProvider } = createTestNavigation({
    url: `/app/${TEST_APP_ID}/workflow`,
    params: { appId: TEST_APP_ID },
  })
  await page.viewport(1400, 900)
  await renderWorkflowBrowserComponent(
    <NavigationProvider>
      <NuqsTestingAdapter>
        <EventEmitterContextProvider>
          <FeaturesProvider>
            <div className="relative isolate h-dvh w-dvw">
              <WorkflowWithDefaultContext nodes={nodes} edges={[]}>
                <WorkflowMain nodes={nodes} edges={[]} viewport={{ x: 0, y: 0, zoom: 1 }} />
              </WorkflowWithDefaultContext>
            </div>
            <AppToaster />
          </FeaturesProvider>
        </EventEmitterContextProvider>
      </NuqsTestingAdapter>
    </NavigationProvider>,
    {
      queryClient,
      resource: { kind: 'app', appId: TEST_APP_ID, mode: 'workflow', collaborationEnabled: false },
      injectWorkflowStoreSliceFn: createWorkflowSlice as InjectWorkflowStoreSliceFn,
      initialStoreState: { isWorkflowDataLoaded: true },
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

const importDialog = () => page.getByRole('dialog', { name: 'app.importApp' })
const backupButton = () =>
  importDialog().getByRole('button', { name: 'workflow.common.backupCurrentDraft' })
const confirmation = () => page.getByRole('alertdialog', { name: 'app.exportSecret.title' })
const openBackdrops = () => document.querySelectorAll('[role="presentation"][data-open]')

it('confirms the backup of a draft with secrets inside the import dialog and keeps the import session', async () => {
  const { downloads } = await renderWorkflow({ importing: true })
  await expect.element(importDialog()).toBeVisible()
  await userEvent.upload(
    document.querySelector<HTMLInputElement>('input[type="file"]')!,
    new File(['kind: app'], 'updated.yml', { type: 'text/yaml' }),
  )
  await expect.element(importDialog().getByText('updated.yml')).toBeVisible()

  await backupButton().click()
  await expect.element(confirmation()).toBeVisible()
  expect(openBackdrops()).toHaveLength(1)

  await userEvent.keyboard('{Escape}')
  await expect.element(confirmation()).not.toBeInTheDocument()
  await expect.element(backupButton()).toHaveFocus()
  await expect.element(importDialog().getByText('updated.yml')).toBeVisible()

  await backupButton().click()
  await confirmation().getByRole('button', { name: 'common.operation.cancel' }).click()
  await expect.element(confirmation()).not.toBeInTheDocument()
  await expect.element(backupButton()).toHaveFocus()

  const pending = hold(exportRequest())
  await backupButton().click()
  await confirmation().getByRole('button', { name: 'app.exportApp' }).click()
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
  await confirmation().getByRole('button', { name: 'app.exportApp' }).click()
  await expect.element(confirmation()).not.toBeInTheDocument()
  expect(exportRequest()).toHaveBeenCalledTimes(2)
  expect(exportRequest()).toHaveBeenLastCalledWith(
    expect.objectContaining({ query: expect.objectContaining({ include_secret: false }) }),
  )
  expect(downloads).toHaveLength(1)
  await expect.element(importDialog()).toBeVisible()
  await expect.element(importDialog().getByText('updated.yml')).toBeVisible()
})

it('confirms the backup on its own when the import dialog closes during the secret check', async () => {
  const { downloads } = await renderWorkflow({ importing: true })
  await expect.element(importDialog()).toBeVisible()
  const pending = hold(fake.console.apps.byAppId.workflows.draft.environmentVariables.get)
  await backupButton().click()
  await pending.arrived
  await userEvent.keyboard('{Escape}')
  await expect.element(importDialog()).not.toBeInTheDocument()

  pending.release()
  await expect.element(confirmation()).toBeVisible()
  await confirmation().getByRole('button', { name: 'app.exportApp' }).click()
  await expect.element(confirmation()).not.toBeInTheDocument()
  expect(downloads).toHaveLength(1)
})

it('downloads a backup without confirmation when the draft has no secrets', async () => {
  environmentVariables = []
  const { downloads } = await renderWorkflow({ importing: true })
  await backupButton().click()
  await expect.poll(() => downloads).toHaveLength(1)
  await expect.element(confirmation()).not.toBeInTheDocument()
  await expect.element(importDialog()).toBeVisible()
})

it('confirms the export of a draft with secrets from the canvas menu without the import dialog', async () => {
  const { downloads } = await renderWorkflow({ importing: false })
  await page.elementLocator(document.querySelector('.react-flow__pane')!).click({ button: 'right' })
  await page.getByRole('menuitem', { name: 'app.exportApp' }).click()
  await expect.element(confirmation()).toBeVisible()
  await expect.element(importDialog()).not.toBeInTheDocument()
  await confirmation().getByRole('checkbox').click()
  await confirmation().getByRole('button', { name: 'app.exportSecret.title' }).click()
  await expect.element(confirmation()).not.toBeInTheDocument()
  expect(downloads).toHaveLength(1)
  expect(exportRequest()).toHaveBeenLastCalledWith(
    expect.objectContaining({ query: expect.objectContaining({ include_secret: true }) }),
  )
})
