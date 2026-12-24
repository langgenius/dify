import { EnvVarValueType } from '@dify/contracts/enterprise-app-deploy/types.gen'
import { onlineManager, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { DeploymentConfiguration } from '../index'

const APP_ID = 'app-1'
const ENVIRONMENT_ID = 'staging'
const WORKFLOW_ID = 'workflow-1'

function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      mutations: { retry: false },
      queries: {
        retry: false,
        staleTime: 5 * 60 * 1000,
      },
    },
  })
}

function ConfigurationSession() {
  const [open, setOpen] = useState(true)
  return open ? (
    <DeploymentConfiguration
      appId={APP_ID}
      embedded
      request={{
        environment: 'Staging',
        environmentId: ENVIRONMENT_ID,
        initialVersion: { id: WORKFLOW_ID, name: 'Release 1' },
        kind: 'deployLatest',
      }}
      version={{ id: WORKFLOW_ID, name: 'Release 1' }}
      onClose={() => setOpen(false)}
    />
  ) : (
    <button type="button" onClick={() => setOpen(true)}>
      Configure deployment
    </button>
  )
}

async function renderConfiguration() {
  const queryClient = createQueryClient()
  await render(
    <QueryClientProvider client={queryClient}>
      <ConfigurationSession />
    </QueryClientProvider>,
  )
  return queryClient
}

const notDeployable = (message: string) =>
  apiError({
    status: 422,
    message,
    code: 'APPDEPLOY_WORKFLOW_NOT_DEPLOYABLE',
    details: { metadata: {}, reason: 'APPDEPLOY_WORKFLOW_NOT_DEPLOYABLE' },
  })

const fake = setupFakeApi({
  console: {
    workspaces: { current: { triggers: { get: () => [] } } },
    enterprise: {
      appDeploy: {
        deploymentService: {
          listAppEnvironments: () => ({ data: [] }),
          deployWorkflow: () => ({
            operation: {
              id: 'operation-1',
              type: 'DEPLOYMENT_OPERATION_TYPE_DEPLOY',
              status: 'DEPLOYMENT_OPERATION_STATUS_IN_PROGRESS',
            },
          }),
          precheckWorkflowDeployment: () => ({ unsupported_nodes: [] }),
          getWorkflowDeploymentOptions: () => ({
            credential_slots: [],
            trigger_subscription_slots: [],
            environment_variable_groups: [],
          }),
        },
      },
    },
  },
})

beforeEach(async () => {
  await page.viewport(1000, 800)
})

describe('Trigger subscriptions', () => {
  const slot = {
    provider_id: 'langgenius/github',
    provider_name: 'GitHub',
    event_name: 'push',
    title: 'Push',
    node_id: 'push',
    candidates: [{ subscription_id: 'repo', display_name: 'Repository' }],
  }

  it('defaults a sole subscription and submits independent choices for the same event', async () => {
    const candidates = [
      ...slot.candidates,
      { subscription_id: 'other', display_name: 'Other repository' },
    ]
    const { getWorkflowDeploymentOptions, deployWorkflow } =
      fake.console.enterprise.appDeploy.deploymentService
    getWorkflowDeploymentOptions.mockReturnValue({
      credential_slots: [],
      environment_variable_groups: [],
      trigger_subscription_slots: [
        slot,
        {
          ...slot,
          node_id: 'review',
          title: 'Review',
          candidates,
        },
        {
          ...slot,
          node_id: 'issues',
          title: 'Issues',
          last_deployed_subscription_id: 'other',
          candidates,
        },
      ],
    })
    await renderConfiguration()
    const deploy = page.getByRole('button', { name: 'common.appMenus.deploy' })
    const push = page.getByRole('combobox', { name: 'Push' })
    const review = page.getByRole('combobox', { name: 'Review' })
    const issues = page.getByRole('combobox', { name: 'Issues' })
    await expect.element(push).toHaveTextContent('Repository')
    await expect.element(review).toHaveTextContent('pluginTrigger.subscription.selectPlaceholder')
    await expect.element(issues).toHaveTextContent('Other repository')
    await expect.element(deploy).toBeEnabled()
    await deploy.click()
    await expect.element(review).toHaveFocus()
    expect(deployWorkflow).not.toHaveBeenCalled()
    await review.click()
    await page.getByRole('option', { name: 'Repository', exact: true }).click()
    await expect.element(review).toHaveTextContent('Repository')
    await expect.element(issues).toHaveTextContent('Other repository')
    await deploy.click()
    await expect
      .poll(() => deployWorkflow)
      .toHaveBeenCalledWith({
        params: { app_id: APP_ID, workflow_id: WORKFLOW_ID, environment_id: ENVIRONMENT_ID },
        body: {
          credentials: [],
          environment_variable_groups: [],
          trigger_subscriptions: [
            { node_id: 'push', subscription_id: 'repo' },
            { node_id: 'review', subscription_id: 'repo' },
            { node_id: 'issues', subscription_id: 'other' },
          ],
        },
      })
  })

  it('blocks deployment with field error when no subscription is available', async () => {
    const { getWorkflowDeploymentOptions, deployWorkflow } =
      fake.console.enterprise.appDeploy.deploymentService
    getWorkflowDeploymentOptions.mockReturnValue({
      credential_slots: [],
      environment_variable_groups: [],
      trigger_subscription_slots: [{ ...slot, candidates: [] }],
    })
    await renderConfiguration()
    const push = page.getByRole('combobox', { name: 'Push' })
    const deploy = page.getByRole('button', { name: 'common.appMenus.deploy' })
    await expect
      .element(push)
      .toHaveTextContent('deployments.deployDrawer.noSubscriptionCandidates')
    await deploy.click()
    await expect.element(push).toHaveFocus()
    expect(deployWorkflow).not.toHaveBeenCalled()
  })
})

describe('DeploymentConfiguration query freshness', () => {
  it('fetches precheck and deployment options again whenever the form is reopened', async () => {
    const { precheckWorkflowDeployment, getWorkflowDeploymentOptions } =
      fake.console.enterprise.appDeploy.deploymentService
    const optionsParams = {
      app_id: APP_ID,
      workflow_id: WORKFLOW_ID,
      environment_id: ENVIRONMENT_ID,
    }

    await renderConfiguration()
    const deploy = page.getByRole('button', { name: 'common.appMenus.deploy' })
    await expect.element(deploy).toBeEnabled()
    await expect
      .element(page.getByText('deployments.deployDrawer.triggerSubscriptions'))
      .not.toBeInTheDocument()
    expect(precheckWorkflowDeployment.mock.calls).toEqual([
      [{ params: { app_id: APP_ID, workflow_id: WORKFLOW_ID } }],
    ])
    expect(getWorkflowDeploymentOptions.mock.calls).toEqual([[{ params: optionsParams }]])

    await page.getByRole('button', { name: 'common.operation.cancel' }).click()
    await expect
      .element(page.getByRole('heading', { name: 'deployments.studio.deployConfiguration' }))
      .not.toBeInTheDocument()
    await page.getByRole('button', { name: 'Configure deployment' }).click()

    await expect.element(deploy).toBeEnabled()
    await expect.poll(() => precheckWorkflowDeployment).toHaveBeenCalledTimes(2)
    await expect.poll(() => getWorkflowDeploymentOptions).toHaveBeenCalledTimes(2)
    expect(getWorkflowDeploymentOptions).toHaveBeenLastCalledWith({ params: optionsParams })
  })

  it('keeps the form while a background refresh checks the workflow again', async () => {
    const { precheckWorkflowDeployment, getWorkflowDeploymentOptions } =
      fake.console.enterprise.appDeploy.deploymentService
    getWorkflowDeploymentOptions.mockImplementation(() => ({
      credential_slots: [],
      trigger_subscription_slots: [],
      environment_variable_groups: [
        {
          from_app: {
            app_id: APP_ID,
            icon: '🤖',
            icon_background: '#FFEAD5',
            icon_type: 'emoji',
            name: 'Main app',
            workflow_id: WORKFLOW_ID,
          },
          environment_variable_slots: [
            {
              key: 'REGION',
              value_type: EnvVarValueType.ENV_VAR_VALUE_TYPE_STRING,
              description: '',
              has_configured_value: false,
              has_last_deployed_value: false,
            },
          ],
        },
      ],
    }))
    const queryClient = await renderConfiguration()
    const deploy = page.getByRole('button', { name: 'common.appMenus.deploy' })
    const field = page.getByRole('textbox')
    await field.fill('eu-west-1')

    const recheck = hold(precheckWorkflowDeployment)
    const refresh = queryClient.refetchQueries()
    await recheck.arrived
    await expect.element(deploy).toBeDisabled()
    await expect.element(field).toHaveFocus()

    recheck.release()
    await refresh
    await expect.element(deploy).toBeEnabled()
    await expect.element(field).toHaveFocus()
    await expect.element(field).toHaveValue('eu-west-1')

    precheckWorkflowDeployment.mockImplementationOnce(() => {
      throw notDeployable('workflow tool dependencies form a cycle')
    })
    await queryClient.refetchQueries()
    await expect
      .element(page.getByRole('alert').getByText('workflow tool dependencies form a cycle'))
      .toBeVisible()
    await expect.element(deploy).toBeDisabled()
    await expect.element(field).toHaveValue('eu-west-1')
  })

  it('waits for a check that is paused while the connection is down', async () => {
    onTestFinished(() => onlineManager.setOnline(true))
    const queryClient = await renderConfiguration()
    const deploy = page.getByRole('button', { name: 'common.appMenus.deploy' })
    await expect.element(deploy).toBeEnabled()

    onlineManager.setOnline(false)
    void queryClient.refetchQueries()
    await expect.element(deploy).toBeDisabled()

    onlineManager.setOnline(true)
    await expect.element(deploy).toBeEnabled()
  })

  it('shows the backend message when precheck fails', async () => {
    fake.console.enterprise.appDeploy.deploymentService.precheckWorkflowDeployment.mockImplementation(
      () => {
        throw notDeployable('workflow tool dependencies form a cycle')
      },
    )

    await renderConfiguration()

    await expect
      .element(page.getByRole('alert').getByText('workflow tool dependencies form a cycle'))
      .toBeVisible()
  })

  it('shows the backend message when deployment options fail', async () => {
    fake.console.enterprise.appDeploy.deploymentService.getWorkflowDeploymentOptions.mockImplementation(
      () => {
        throw notDeployable('workflow deployment options are invalid')
      },
    )

    await renderConfiguration()

    await expect
      .element(page.getByRole('alert').getByText('workflow deployment options are invalid'))
      .toBeVisible()
  })
})
