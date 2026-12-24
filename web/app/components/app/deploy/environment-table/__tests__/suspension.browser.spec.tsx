import type { EnvironmentDeployment } from '@dify/contracts/enterprise-app-deploy/types.gen'
import { EnvironmentStatus, RuntimeState } from '@dify/contracts/enterprise-app-deploy/types.gen'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import common from '@/i18n/locales/en-US/common.json'
import deployments from '@/i18n/locales/en-US/deployments.json'
import workflowHistory from '@/i18n/locales/en-US/workflow-history.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import commonZh from '@/i18n/locales/zh-Hans/common.json'
import deploymentsZh from '@/i18n/locales/zh-Hans/deployments.json'
import { consoleQuery } from '@/service/console'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { appWorkflowQueryOptions } from '@/service/workflow-queries'
import {
  createConsoleQueryClient,
  createConsoleQueryWrapper,
  seedAppDetail,
} from '@/test/console/query-data'
import { apiError, hold, networkError, setupFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createWorkflowResponseFixture } from '@/test/fixtures/workflow-response'
import { createTestNavigation } from '@/test/navigation'
import { BuiltInEnvironmentCard } from '../../built-in-environment-card'
import { SuspensionNotice } from '../../shared/suspension-notice'
import { AppDeployStateBoundary } from '../../state'
import { EnvironmentTable } from '../index'
import { EnvironmentRow } from '../row'

vi.unmock('react-i18next')

const runningRow: EnvironmentDeployment = {
  deployment_id: 'deployment',
  environment: {
    id: 'production',
    display_name: 'Production',
    description: '',
    status: EnvironmentStatus.ENVIRONMENT_STATUS_READY,
  },
  access: { enable_api: true, enable_site: true, enable_mcp: false, enable_trigger: false },
  deployment: {
    runtimeState: RuntimeState.RUNTIME_STATE_RUNNING,
    current_version: { id: 'release', marked_name: 'Release 2', version: '2' },
  },
}

let builtInPaused = false
let environmentRow = runningRow
beforeEach(() => {
  builtInPaused = false
  environmentRow = runningRow
})
const fake = setupFakeApi({
  console: {
    enterprise: {
      appDeploy: {
        deploymentService: {
          listAppEnvironments: () => ({
            data: [{ ...environmentRow.environment, in_use: true }],
            built_in_suspension: { suspended: builtInPaused },
          }),
          listEnvironmentDeployments: () => ({ environment_deployments: [environmentRow] }),
          suspendBuiltInApp: () => {
            builtInPaused = true
            return { suspension: { suspended: true } }
          },
          resumeBuiltInApp: () => {
            builtInPaused = false
            return { suspension: { suspended: false } }
          },
          suspendDeployment: () => {
            environmentRow = {
              ...environmentRow,
              deployment: { ...environmentRow.deployment!, suspended_at: 1800000000 },
            }
            return {}
          },
          resumeDeployment: () => {
            environmentRow = {
              ...environmentRow,
              deployment: { ...environmentRow.deployment!, suspended_at: undefined },
            }
            return {}
          },
        },
      },
    },
  },
})

async function renderSuspension(locale = 'en-US', client = createConsoleQueryClient()) {
  await page.viewport(1440, 900)
  const i18n = createInstance()
  await i18n.init({
    lng: locale,
    keySeparator: false,
    resources: {
      'en-US': { common, deployments, workflow, workflowHistory },
      'zh-Hans': { common: commonZh, deployments: deploymentsZh, workflow, workflowHistory },
    },
  })
  seedAppDetail(client, createAppDetailFixture({ id: 'app', name: 'Finance app' }))
  client.setQueryData(
    appWorkflowQueryOptions('app').queryKey,
    createWorkflowResponseFixture({ id: 'release', marked_name: 'Release 2' }),
  )
  client.setQueryData(
    consoleQuery.apps.byAppId.server.get.queryKey({ input: { params: { app_id: 'app' } } }),
    {
      id: 'mcp',
      name: 'MCP',
      server_code: 'code',
      description: '',
      parameters: {},
      status: 'inactive',
    },
  )
  const { wrapper: Wrapper } = createConsoleQueryWrapper({ queryClient: client })
  const { NavigationProvider } = createTestNavigation({
    url: '/app/app/deploy',
    params: { appId: 'app' },
  })
  const screen = await render(
    <NavigationProvider>
      <Wrapper>
        <I18nextProvider i18n={i18n}>
          <AppDeployStateBoundary appId="app">
            <main className="isolate flex min-h-dvh flex-col gap-6 bg-background-body p-6">
              <BuiltInEnvironmentCard canViewAccessPoint={false} />
              <EnvironmentTable appId="app" canViewAccessPoint={false} onUndeploy={() => {}} />
            </main>
          </AppDeployStateBoundary>
        </I18nextProvider>
      </Wrapper>
    </NavigationProvider>,
  )
  await expect
    .element(
      page.getByRole('button', {
        name: locale === 'en-US' ? 'Production · More actions' : 'Production · 更多操作',
      }),
    )
    .toBeVisible()
  return { ...screen, queryClient: client }
}

it('keeps built-in pause and resume in sync when the environment list cannot refresh', async () => {
  const client = createConsoleQueryClient({ invalidation: createMutationInvalidation() })
  await renderSuspension('en-US', client)
  const service = fake.console.enterprise.appDeploy.deploymentService
  const pause = page.getByRole('button', { name: 'Pause', exact: true })
  await pause.click()
  const dialog = page.getByRole('alertdialog', { name: 'Pause service' })
  service.listAppEnvironments.mockClear().mockImplementation(() => {
    throw networkError()
  })
  await dialog.getByRole('button', { name: 'Pause', exact: true }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  await vi.waitFor(() => expect(client.isFetching()).toBe(0))

  const resume = page.getByRole('button', { name: 'Resume', exact: true })
  await expect.element(resume).toBeEnabled()
  expect(service.listAppEnvironments).toHaveBeenCalled()
  await resume.click()
  await expect.element(pause).toBeEnabled()
  expect(service.resumeBuiltInApp).toHaveBeenCalledExactlyOnceWith({ params: { app_id: 'app' } })
})

for (const builtIn of [true, false]) {
  it(`${builtIn ? 'built-in' : 'environment'} pause requires confirmation, survives pending Escape and failure, then resumes directly`, async () => {
    await renderSuspension()
    const service = fake.console.enterprise.appDeploy.deploymentService
    const pause = builtIn ? service.suspendBuiltInApp : service.suspendDeployment
    const resume = builtIn ? service.resumeBuiltInApp : service.resumeDeployment
    const expectedInput = {
      params: builtIn
        ? { app_id: 'app' }
        : { app_id: 'app', environment_id: 'production', workflow_id: 'release' },
    }
    const openPause = async () => {
      if (builtIn) await page.getByRole('button', { name: 'Pause', exact: true }).click()
      else {
        await page.getByRole('button', { name: 'Production · More actions' }).click()
        await page.getByRole('menuitem', { name: 'Pause', exact: true }).click()
      }
    }
    expect(pause).not.toHaveBeenCalled()
    await openPause()
    const dialog = page.getByRole('alertdialog', { name: 'Pause service' })
    await expect.element(dialog).toBeVisible()
    await expect
      .element(dialog)
      .toHaveAccessibleDescription(
        `Pausing will stop Finance app from serving in the ${builtIn ? 'Built-in' : 'Production'} environment. The deployed version will be preserved. Other environments will not be affected.`,
      )
    expect(pause).not.toHaveBeenCalled()
    await expect.element(dialog.getByRole('button', { name: 'Cancel' })).toHaveFocus()
    await dialog.getByRole('button', { name: 'Cancel' }).click()
    await expect.element(dialog).not.toBeInTheDocument()
    await expect
      .element(
        page.getByRole('button', {
          name: builtIn ? 'Pause' : 'Production · More actions',
          exact: true,
        }),
      )
      .toHaveFocus()
    expect(pause).not.toHaveBeenCalled()
    await openPause()
    await expect.element(dialog).toBeVisible()
    await userEvent.keyboard('{Escape}')
    await expect.element(dialog).not.toBeInTheDocument()
    expect(pause).not.toHaveBeenCalled()
    await openPause()
    await expect.element(dialog).toBeVisible()
    const pending = builtIn ? hold(service.suspendBuiltInApp) : hold(service.suspendDeployment)
    const confirm = dialog.getByRole('button', { name: 'Pause', exact: true })
    await expect.element(confirm).toBeEnabled()
    // Same-task activation checks the request guard before React commits loading.
    const confirmButton = confirm.element()
    if (!(confirmButton instanceof HTMLButtonElement))
      throw new TypeError('Expected a confirm button')
    confirmButton.click()
    confirmButton.click()
    expect(await pending.arrived).toEqual(expectedInput)
    await expect.element(confirm).toBeDisabled()
    await expect.element(dialog.getByRole('button', { name: 'Cancel' })).toBeDisabled()
    await userEvent.keyboard('{Escape}')
    await userEvent.keyboard('{Enter}')
    await expect.element(dialog).toBeVisible()
    expect(pause).toHaveBeenCalledTimes(1)
    pending.reject(apiError({ status: 500, message: 'Pause failed' }))
    await expect.element(confirm).toBeEnabled()
    await expect.element(dialog).toBeVisible()
    await confirm.click()
    await expect.element(dialog).not.toBeInTheDocument()
    expect(pause).toHaveBeenCalledTimes(2)
    expect(pause).toHaveBeenLastCalledWith(expectedInput)
    const resumeButton = page.getByRole('button', { name: 'Resume', exact: true })
    await expect.element(resumeButton).toBeEnabled()
    await resumeButton.click()
    await vi.waitFor(() => expect(resume).toHaveBeenCalledExactlyOnceWith(expectedInput))
    await expect.element(dialog).not.toBeInTheDocument()
  })
}

it('keeps the confirmed environment and workflow snapshot when the deployment changes while open', async () => {
  const { queryClient } = await renderSuspension()
  await page.getByRole('button', { name: 'Production · More actions' }).click()
  await page.getByRole('menuitem', { name: 'Pause', exact: true }).click()
  const dialog = page.getByRole('alertdialog', { name: 'Pause service' })
  await expect.element(dialog).toBeVisible()
  environmentRow = {
    ...environmentRow,
    environment: { ...environmentRow.environment, display_name: 'Renamed environment' },
    deployment: {
      ...environmentRow.deployment!,
      current_version: { id: 'new-release', marked_name: 'Release 3', version: '3' },
      suspended_at: 1800000000,
    },
  }
  await queryClient.refetchQueries({
    queryKey: consoleQuery.enterprise.appDeploy.deploymentService.key(),
  })
  await expect
    .element(dialog)
    .toHaveAccessibleDescription(
      'Pausing will stop Finance app from serving in the Production environment. The deployed version will be preserved. Other environments will not be affected.',
    )
  await dialog.getByRole('button', { name: 'Pause', exact: true }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  expect(
    fake.console.enterprise.appDeploy.deploymentService.suspendDeployment,
  ).toHaveBeenCalledExactlyOnceWith({
    params: { app_id: 'app', environment_id: 'production', workflow_id: 'release' },
  })
  expect(
    fake.console.enterprise.appDeploy.deploymentService.resumeDeployment,
  ).not.toHaveBeenCalled()
})

it('renders the exact Simplified Chinese confirmation for both environments and cancels without requests', async () => {
  await renderSuspension('zh-Hans')
  for (const environment of ['内置', 'Production']) {
    if (environment === '内置')
      await page.getByRole('button', { name: '暂停', exact: true }).click()
    else {
      await page.getByRole('button', { name: 'Production · 更多操作' }).click()
      await page.getByRole('menuitem', { name: '暂停', exact: true }).click()
    }
    const dialog = page.getByRole('alertdialog', { name: '暂停服务' })
    await expect.element(dialog).toBeVisible()
    await expect
      .element(dialog)
      .toHaveAccessibleDescription(
        `暂停后，Finance app 在 ${environment} 环境中将停止对外服务，当前部署的版本会保留，其他环境不受影响。`,
      )
    await expect.element(dialog.getByRole('button', { name: '暂停', exact: true })).toBeEnabled()
    await dialog.getByRole('button', { name: '取消' }).click()
    await expect.element(dialog).not.toBeInTheDocument()
  }
  expect(
    fake.console.enterprise.appDeploy.deploymentService.suspendBuiltInApp,
  ).not.toHaveBeenCalled()
  expect(
    fake.console.enterprise.appDeploy.deploymentService.suspendDeployment,
  ).not.toHaveBeenCalled()
})

it('shows pause provenance and allows resuming a failed initial deployment', async () => {
  await page.viewport(1440, 900)
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { deployments, workflow, workflowHistory } },
    keySeparator: false,
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const row: EnvironmentDeployment = {
    deployment_id: 'deployment',
    environment: {
      id: 'production',
      display_name: 'Production',
      description: '',
      status: EnvironmentStatus.ENVIRONMENT_STATUS_READY,
    },
    access: { enable_api: true, enable_site: true, enable_mcp: false, enable_trigger: false },
    deployment: {
      runtimeState: RuntimeState.RUNTIME_STATE_RUNNING,
      current_version: { id: 'release', marked_name: 'Release 2', version: '2' },
      suspended_at: 1800000000,
      suspended_by: { id: 'admin', display_name: 'Minco', type: 'OPERATOR_TYPE_ACCOUNT' },
    },
  }
  const content = (value: EnvironmentDeployment) => (
    <QueryClientProvider client={client}>
      <I18nextProvider i18n={i18n}>
        <table className="w-full min-w-260 table-fixed">
          <tbody>
            <EnvironmentRow
              appId="app"
              canViewAccessPoint={false}
              row={value}
              onOpenDeployment={() => {}}
              onOpenPause={() => {}}
              onOpenUndeploy={() => {}}
            />
          </tbody>
        </table>
      </I18nextProvider>
    </QueryClientProvider>
  )
  const screen = await render(content(row))
  await expect.element(page.getByRole('button', { name: 'Resume', exact: true })).toBeEnabled()
  const paused = page.getByRole('button', { name: 'Paused', exact: true })
  const provenance = page.getByRole('dialog', { name: 'Paused', exact: true })
  paused.element().focus()
  await userEvent.keyboard('{Enter}')
  await expect.element(provenance).toBeVisible()
  await expect.element(provenance).toMatchTextContent(/Paused by Minco ·/)
  await expect.element(provenance).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(provenance).not.toBeInTheDocument()
  await expect.element(paused).toHaveFocus()
  await paused.click()
  await expect.element(provenance).toBeVisible()
  await paused.click()
  await screen.rerender(
    content({
      ...row,
      deployment: {
        suspended_at: row.deployment!.suspended_at,
        suspended_by: {
          id: 'admin',
          display_name: 'Minco',
          type: 'OPERATOR_TYPE_DASHBOARD_ACCOUNT',
        },
        runtimeState: RuntimeState.RUNTIME_STATE_UNDEPLOYED,
        latest_operation: {
          id: 'failed-deploy',
          type: 'DEPLOYMENT_OPERATION_TYPE_DEPLOY',
          status: 'DEPLOYMENT_OPERATION_STATUS_FAILED',
          target_version: { id: 'release', marked_name: 'Release 2', version: '2' },
          operator: { id: 'deployer', display_name: 'Deployer', type: 'OPERATOR_TYPE_ACCOUNT' },
          activity_at: 1800000001,
        },
      },
    }),
  )
  await page.getByRole('button', { name: 'Paused', exact: true }).click()
  await expect.element(page.getByText(/Paused from Admin Dashboard ·/)).toBeVisible()
  await page.getByRole('button', { name: 'Paused', exact: true }).click()
  await expect.element(page.getByRole('button', { name: 'Resume', exact: true })).toBeEnabled()
  await page.getByRole('button', { name: 'Resume', exact: true }).click()
  await vi.waitFor(() =>
    expect(
      fake.console.enterprise.appDeploy.deploymentService.resumeDeployment,
    ).toHaveBeenCalledExactlyOnceWith({
      params: { app_id: 'app', environment_id: 'production', workflow_id: 'release' },
    }),
  )
})

it('explains endpoint unavailability while paused and links to Deploy', async () => {
  const i18n = createInstance()
  await i18n.init({ lng: 'en-US', resources: { 'en-US': { deployments } }, keySeparator: false })
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  })
  client.setQueryData(
    consoleQuery.enterprise.appDeploy.deploymentService.listAppEnvironments.queryKey({
      input: { params: { app_id: 'app' } },
    }),
    {
      data: [
        {
          id: 'production',
          display_name: 'Production',
          description: '',
          status: EnvironmentStatus.ENVIRONMENT_STATUS_READY,
          in_use: true,
          suspended_at: 1800000000,
        },
      ],
    },
  )
  const content = (accessPoint: boolean, canDeploy = true) => (
    <QueryClientProvider client={client}>
      <I18nextProvider i18n={i18n}>
        <SuspensionNotice
          appId="app"
          environmentId="production"
          accessPoint={accessPoint}
          canDeploy={canDeploy}
        />
      </I18nextProvider>
    </QueryClientProvider>
  )
  const { NavigationProvider } = createTestNavigation({ url: '/app/app/access-api' })
  const screen = await render(content(true), { wrapper: NavigationProvider })
  await expect.element(page.getByText('Service in this environment is paused')).toBeVisible()
  await expect
    .element(
      page.getByText(
        'None of the endpoints below are reachable. You can still change the configuration here, and it takes effect when you resume.',
      ),
    )
    .toBeVisible()
  await expect
    .element(page.getByRole('link', { name: 'Go to Deploy' }))
    .toHaveAttribute('href', '/app/app/deploy')
  await screen.rerender(content(false))
  await expect.element(page.getByText("Deploying won't resume the service.")).toBeVisible()
  await screen.rerender(content(true, false))
  await expect.element(page.getByText('Service in this environment is paused')).toBeVisible()
  await expect.element(page.getByRole('link', { name: 'Go to Deploy' })).not.toBeInTheDocument()
})
