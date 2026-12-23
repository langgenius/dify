import type { NodeProps } from 'reactflow'
import type { CommonNodeType } from '../../../types'
import type { AgentV2NodeType } from '../../agent-v2/types'
import { TooltipProvider } from '@langgenius/dify-ui/tooltip'
import ReactFlow, { ReactFlowProvider } from 'reactflow'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { consoleQuery } from '@/service/console'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import { seedToolProviders } from '@/test/console/tool-providers'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { CanvasNodesCatalogProbe } from '../../../__tests__/canvas-nodes-catalog-probe'
import {
  createStoresFromOptions,
  createWorkflowWrapper,
} from '../../../__tests__/workflow-test-providers'
import { fullWorkflowAccessControl } from '../../../hooks-store/store'
import { BlockEnum } from '../../../types'
import { AgentV2Node } from '../../agent-v2/node'
import toolDefault from '../../tool/default'
import BaseNode from '../node'
import 'reactflow/dist/style.css'
import '../../../style.css'

const agentId = '7540067d-fcde-46f9-966c-71833049e53a'
const workflowProvider = createToolProviderFixture({
  id: 'locked-provider',
  type: 'workflow',
  workflow_app_status: 'disabled',
})

setupFakeApi({
  console: {
    agent: {
      byAgentId: {
        get: async () => {
          throw apiError({
            status: 403,
            code: 'agent_disabled',
            message: 'Agent unavailable',
            details: { details: { id: agentId, name: 'Research Agent', icon: '🧪' } },
          })
        },
      },
    },
  },
})

function PlanLimitNode({ id, data }: NodeProps<CommonNodeType>) {
  return (
    <BaseNode id={id} data={data}>
      {data.type === BlockEnum.AgentV2 ? (
        <AgentV2Node id={id} data={data as AgentV2NodeType} />
      ) : (
        <div />
      )}
    </BaseNode>
  )
}

const nodeTypes = { planLimit: PlanLimitNode }

async function renderNode(data: CommonNodeType, role: 'normal' | 'owner') {
  await page.viewport(800, 600)
  const { queryClient } = createConsoleQueryWrapper({
    appDslVersion: '0.6.0',
    currentWorkspace: { role },
  })
  onTestFinished(() => queryClient.clear())
  seedModelProviderQueries(queryClient)
  seedToolProviders(queryClient, {
    builtInTools: [],
    customTools: [],
    workflowTools: [workflowProvider],
    mcpTools: [],
  })
  queryClient.setQueryData(consoleQuery.spec.schemaDefinitions.get.queryKey(), [])
  queryClient.setQueryData(consoleQuery.workspaces.current.triggers.get.queryKey({ input: {} }), [])
  queryClient.setQueryData(consoleQuery.rag.pipelines.recommendedPlugins.get.queryKey(), {
    installed_recommended_plugins: [],
    uninstalled_recommended_plugins: [],
  })
  const stores = createStoresFromOptions({
    hooksStoreProps: { accessControl: fullWorkflowAccessControl },
  })
  const Wrapper = createWorkflowWrapper(stores, undefined, queryClient)
  const nodeData = { ...data, selected: true }
  await render(
    <Wrapper>
      <ReactFlowProvider>
        <TooltipProvider>
          <CanvasNodesCatalogProbe />
          <div style={{ width: 740, height: 400 }}>
            <ReactFlow
              defaultNodes={[
                {
                  id: 'node',
                  type: 'planLimit',
                  data: nodeData,
                  selected: true,
                  position: { x: 180, y: 140 },
                },
              ]}
              nodeTypes={nodeTypes}
              nodesFocusable={false}
            />
          </div>
        </TooltipProvider>
      </ReactFlowProvider>
    </Wrapper>,
  )
  return stores.store
}

it('retains a disabled Workflow tool node, explains the limit and disables the run action', async () => {
  const data: CommonNodeType = {
    ...toolDefault.defaultValue,
    type: BlockEnum.Tool,
    title: 'Call Research Workflow',
    desc: '',
    provider_type: 'workflow',
    provider_id: workflowProvider.id,
  }
  const store = await renderNode(data, 'normal')

  const node = page.getByRole('button', { name: data.title })
  const explanation = 'billing.planLimit.nodeContactAdminDescription'
  await expect.element(node).toHaveAttribute('aria-disabled', 'true')
  await expect.element(node).toHaveAccessibleDescription(explanation)
  await node.hover()
  await expect.element(page.getByRole('tooltip')).toHaveTextContent(explanation)
  const run = page.getByRole('button', { name: 'workflow.panel.runThisStep' })
  await expect.element(run).toBeDisabled()
  run.element().focus()
  await userEvent.keyboard('{Enter}')
  expect(store.getState().pendingSingleRun).toBeFalsy()
  await userEvent.keyboard('{Escape}')

  const output = page.getByRole('button', { name: 'workflow.common.addBlock' }).last()
  await expect.element(output).toBeVisible()
  const handle = output.element().closest('[data-handleid="source"]')!
  const handleBounds = handle.getBoundingClientRect()
  const outputBounds = output.element().getBoundingClientRect()
  await page.elementLocator(handle).click({
    position: {
      x: outputBounds.left + 1 - handleBounds.left,
      y: outputBounds.top + 1 - handleBounds.top,
    },
  })
  await expect
    .element(page.getByRole('searchbox', { name: 'workflow.tabs.searchBlock' }))
    .toBeVisible()
})

// spec: agent-v2-workflow-execution/open-a-workflow-with-a-quota-disabled-roster-agent
it('retains the locked Roster Agent name and explains how the owner can restore access', async () => {
  const data: AgentV2NodeType = {
    type: BlockEnum.AgentV2,
    title: 'Call Agent',
    desc: '',
    agent_node_kind: 'dify_agent',
    version: '2',
    agent_binding: { binding_type: 'roster_agent', agent_id: agentId },
  }
  await renderNode(data, 'owner')

  await expect.element(page.getByText('Research Agent')).toBeVisible()
  const node = page.getByRole('button', { name: data.title })
  const explanation = 'billing.planLimit.nodeUpgradeDescription'
  await expect.element(node).toHaveAttribute('aria-disabled', 'true')
  await node.hover()
  await expect.element(page.getByRole('tooltip')).toHaveTextContent(explanation)
  await expect
    .element(page.getByRole('button', { name: 'workflow.panel.runThisStep' }))
    .toBeDisabled()
})
