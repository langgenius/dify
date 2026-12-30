import type { ToolProviderApiEntityResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { AgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import { Suspense } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { defaultAgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import { AgentComposerProvider } from '@/features/agent-v2/agent-composer/provider'
import agentV2 from '@/i18n/locales/en-US/agent-v-2.json'
import billing from '@/i18n/locales/en-US/billing.json'
import common from '@/i18n/locales/en-US/common.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { I18nClientProvider } from '@/test/i18n-provider'
import { AgentTools } from '..'

vi.unmock('react-i18next')

const workflowToolId = '00000000-0000-4000-8000-000000000001'
const workflowName = 'Child Workflow'
const actionName = 'Run child Workflow'
const workflowProvider = {
  id: workflowToolId,
  name: 'child_workflow',
  label: { en_US: workflowName },
  description: { en_US: '' },
  author: 'Editor',
  icon: { content: '🤖', background: '#EFF4FF' },
  type: 'workflow',
  workflow_app_id: '00000000-0000-4000-8000-000000000002',
  workflow_app_status: 'disabled',
  tools: [
    {
      name: 'child_workflow',
      label: { en_US: actionName },
      description: { en_US: '' },
      author: 'Editor',
    },
  ],
} satisfies ToolProviderApiEntityResponse

const initialDraft: AgentSoulConfigFormState = {
  ...defaultAgentSoulConfigFormState,
  tools: [
    {
      id: workflowToolId,
      name: workflowProvider.name,
      kind: 'provider',
      providerType: 'workflow',
      iconClassName: '',
      credentialVariant: 'none',
      actions: [
        {
          id: 'run_child_workflow',
          name: actionName,
          toolName: 'child_workflow',
          description: '',
        },
      ],
    },
  ],
}

setupFakeApi({
  console: {
    workspaces: {
      current: {
        tools: {
          api: { get: () => [] },
          builtin: { get: () => [] },
          mcp: { get: () => [] },
          workflow: { get: () => [workflowProvider] },
        },
      },
    },
  },
})

// spec: agent-v2-composer/review-a-workflow-tool-disabled-by-plan-limits
it('shows why an existing Workflow tool is locked and still lets the editor remove it', async () => {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    currentWorkspace: { role: 'editor' },
    systemFeatures: { deployment_edition: 'CLOUD' },
  })
  await render(
    <ConsoleProvider>
      <I18nClientProvider locale="en-US" resource={{ 'en-US': { agentV2, billing, common } }}>
        <AgentComposerProvider initialDraft={initialDraft}>
          <Suspense fallback={null}>
            <AgentTools />
          </Suspense>
        </AgentComposerProvider>
      </I18nClientProvider>
    </ConsoleProvider>,
  )

  const workflow = page.getByRole('button', { name: workflowName })
  const message =
    'This node is unavailable due to plan limits. Ask the workspace owner or an admin to upgrade the plan.'
  await expect.element(workflow).toHaveAttribute('aria-disabled', 'true')
  await workflow.hover()
  await expect.element(page.getByText(message)).toBeVisible()
  await expect.element(workflow).toHaveAccessibleDescription(message)
  await expect.element(page.getByText(actionName)).not.toBeInTheDocument()

  await page.getByRole('button', { name: 'Remove all tools' }).click()
  const confirmation = page.getByRole('alertdialog', { name: 'Remove all tools' })
  await expect.element(confirmation).toHaveAccessibleDescription(workflowName)
  await confirmation.getByRole('button', { name: 'Remove' }).click()
  await expect.element(page.getByText('No tools yet')).toBeVisible()
})
