import type {
  UnsupportedNode,
  WorkflowAsToolDependency,
  WorkflowReference,
} from '@dify/contracts/enterprise-app-deploy/types.gen'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { render as renderBrowser } from 'vitest-browser-react'
import deploymentsEn from '@/i18n/locales/en-US/deployments.json'
import deploymentsZh from '@/i18n/locales/zh-Hans/deployments.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { DeploymentPrecheckAlert } from '../deployment-precheck-alert'

vi.unmock('react-i18next')

async function render(ui: React.ReactElement, lng: 'en-US' | 'zh-Hans' = 'en-US') {
  const { wrapper: Wrapper } = createConsoleQueryWrapper()
  const i18n = createInstance()
  await i18n.init({
    lng,
    resources: {
      'en-US': { deployments: deploymentsEn },
      'zh-Hans': { deployments: deploymentsZh },
    },
    keySeparator: false,
  })
  return renderBrowser(
    <Wrapper>
      <I18nextProvider i18n={i18n}>{ui}</I18nextProvider>
    </Wrapper>,
  )
}

function workflowReference(name: string, suffix: string): WorkflowReference {
  return {
    app_id: `app-${suffix}`,
    icon: '🤖',
    icon_background: '#FFEAD5',
    icon_type: 'emoji',
    name,
    workflow_id: `workflow-${suffix}`,
  }
}

function workflowAsToolDependency(...paths: WorkflowReference[][]): WorkflowAsToolDependency {
  return {
    paths: paths.map((workflows) => ({ workflows })),
  }
}

function unsupportedNode(id: string, owner: Partial<UnsupportedNode> = {}): UnsupportedNode {
  return {
    id,
    title: 'Slack',
    type: 'trigger-webhook',
    ...owner,
  }
}

describe('DeploymentPrecheckAlert', () => {
  it('does not show a source for an unsupported node from the deployed app', async () => {
    await render(<DeploymentPrecheckAlert nodes={[unsupportedNode('root-node')]} />)

    await expect.element(page.getByText('Slack')).toBeInTheDocument()
    await expect.element(page.getByRole('button', { name: /From/ })).not.toBeInTheDocument()
    await expect
      .element(page.getByText('Support for these node types is coming in a future release.'))
      .toBeInTheDocument()
    await expect.element(page.getByText(/Migrate legacy Human Input nodes/)).not.toBeInTheDocument()
  })

  it('shows migration guidance only for root legacy human-input nodes', async () => {
    await render(
      <DeploymentPrecheckAlert
        nodes={[
          unsupportedNode('legacy-hitl', {
            title: '人工审批',
            type: 'human-input',
          }),
        ]}
      />,
      'zh-Hans',
    )

    const alert = page.getByRole('alert')
    await expect.element(alert.getByText('人工审批')).toBeVisible()
    await expect.element(alert.getByRole('button', { name: /来自/ })).not.toBeInTheDocument()
    await expect
      .element(alert.getByText('请在工作流编辑器中将旧版人工介入节点迁移至新版，然后重新发布。'))
      .toBeVisible()
    await expect.element(alert.getByText('未来版本将支持这些节点类型。')).not.toBeInTheDocument()
  })

  it('keeps future-release guidance for subworkflow human-input nodes', async () => {
    const root = workflowReference('主应用', 'root')
    const subworkflow = workflowReference('订单审批子流程', 'order')
    await render(
      <DeploymentPrecheckAlert
        nodes={[
          unsupportedNode('child-hitl', {
            title: '人工审批',
            type: 'human-input',
            workflow_as_tool_dependency: workflowAsToolDependency([root, subworkflow]),
          }),
        ]}
      />,
      'zh-Hans',
    )

    const alert = page.getByRole('alert')
    await expect.element(alert.getByText('人工审批')).toBeVisible()
    await expect
      .element(alert.getByRole('button', { name: '人工审批: 来自 订单审批子流程' }))
      .toBeVisible()
    await expect.element(alert.getByText('未来版本将支持这些节点类型。')).toBeVisible()
    await expect
      .element(alert.getByText('请在工作流编辑器中将旧版人工介入节点迁移至新版，然后重新发布。'))
      .not.toBeInTheDocument()
  })

  it('separates same-titled root and subworkflow human-input nodes in mixed precheck results', async () => {
    const root = workflowReference('主应用', 'root')
    const subworkflow = workflowReference('订单审批子流程', 'order')
    await render(
      <DeploymentPrecheckAlert
        nodes={[
          unsupportedNode('root-hitl', {
            title: '人工审批',
            type: 'human-input',
          }),
          unsupportedNode('child-hitl', {
            title: '人工审批',
            type: 'human-input',
            workflow_as_tool_dependency: workflowAsToolDependency([root, subworkflow]),
          }),
          unsupportedNode('other-node', {
            title: 'Webhook 触发器',
            type: 'trigger-webhook',
          }),
        ]}
      />,
      'zh-Hans',
    )

    const migrationSection = page.getByRole('region', {
      name: '它包含需要迁移的旧版人工介入节点：',
    })
    const unsupportedSection = page.getByRole('region', {
      name: '它包含尚不支持的节点类型：',
    })

    await expect.element(migrationSection.getByText('人工审批')).toBeVisible()
    await expect
      .element(migrationSection.getByRole('button', { name: /来自/ }))
      .not.toBeInTheDocument()
    await expect
      .element(
        migrationSection.getByText(
          '请在工作流编辑器中将旧版人工介入节点迁移至新版，然后重新发布。',
        ),
      )
      .toBeVisible()
    await expect.element(migrationSection.getByText('Webhook 触发器')).not.toBeInTheDocument()
    await expect
      .element(migrationSection.getByText('未来版本将支持这些节点类型。'))
      .not.toBeInTheDocument()

    await expect.element(unsupportedSection.getByText('人工审批')).toBeVisible()
    await expect.element(unsupportedSection.getByText('Webhook 触发器')).toBeVisible()
    await expect.element(unsupportedSection.getByText('未来版本将支持这些节点类型。')).toBeVisible()
    await expect
      .element(
        unsupportedSection.getByText(
          '请在工作流编辑器中将旧版人工介入节点迁移至新版，然后重新发布。',
        ),
      )
      .not.toBeInTheDocument()

    await unsupportedSection.getByRole('button', { name: '人工审批: 来自 订单审批子流程' }).click()
    const preview = page.getByRole('dialog', { name: '人工审批' })
    await expect.element(preview).toBeVisible()
    await expect.poll(() => preview.getByRole('link').elements().length).toBe(1)
    await expect
      .element(preview.getByRole('link', { name: /主应用.*订单审批子流程/ }))
      .toHaveAttribute('href', '/app/app-order/workflow')
  })

  it('shows the leaf subworkflow name and its complete dependency path', async () => {
    const root = workflowReference('Deployed app', 'root')
    const translation = workflowReference('Translation', 'translation')
    const source = workflowReference('Order fulfillment', 'order')
    await render(
      <DeploymentPrecheckAlert
        nodes={[
          unsupportedNode('child-node', {
            workflow_as_tool_dependency: workflowAsToolDependency([root, translation, source]),
          }),
        ]}
      />,
    )

    await page.getByRole('button', { name: 'Slack: From Order fulfillment' }).hover()

    const preview = page.getByRole('dialog', { name: 'Slack' })
    const sourceLink = preview.getByRole('link', {
      name: /Deployed app.*Translation.*Order fulfillment/,
    })
    await expect.element(sourceLink).toHaveAttribute('href', '/app/app-order/workflow')
    await expect.element(sourceLink).toHaveAttribute('target', '_blank')
  })

  it('includes the deployed app when matching nodes also come from workflow-as-tool paths', async () => {
    const root = workflowReference('Deployed app', 'root')
    const orderSource = workflowReference('Order fulfillment', 'order')
    const auditSource = workflowReference('Audit workflow', 'audit')
    const sharedSource = workflowReference('Shared workflow', 'shared')
    const orderPath = [root, orderSource, sharedSource]
    const auditPath = [root, auditSource, sharedSource]
    await render(
      <DeploymentPrecheckAlert
        nodes={[
          unsupportedNode('root-node'),
          unsupportedNode('order-node-1', {
            workflow_as_tool_dependency: workflowAsToolDependency(orderPath),
          }),
          unsupportedNode('order-node-2', {
            workflow_as_tool_dependency: workflowAsToolDependency(orderPath),
          }),
          unsupportedNode('audit-node', {
            workflow_as_tool_dependency: workflowAsToolDependency(auditPath),
          }),
        ]}
      />,
    )

    await expect.element(page.getByText('Slack', { exact: true })).toBeVisible()

    await page.getByRole('button', { name: 'Slack: From 3 nodes' }).click()

    const preview = page.getByRole('dialog', { name: 'Slack' })
    await expect.element(preview).toBeVisible()
    await expect.poll(() => preview.getByRole('link').elements().length).toBe(3)
    await expect
      .element(preview.getByRole('link', { name: 'Deployed app' }))
      .toHaveAttribute('href', '/app/app-root/workflow')
    await expect
      .element(
        preview.getByRole('link', {
          name: /Deployed app.*Order fulfillment.*Shared workflow/,
        }),
      )
      .toBeInTheDocument()
    await expect
      .element(
        preview.getByRole('link', {
          name: /Deployed app.*Audit workflow.*Shared workflow/,
        }),
      )
      .toBeInTheDocument()
  })
})

beforeEach(async () => {
  await page.viewport(1000, 800)
  onTestFinished(guardUnexpectedFetch())
})
