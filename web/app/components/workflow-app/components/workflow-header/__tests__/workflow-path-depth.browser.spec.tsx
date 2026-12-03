import type { CloudPlan } from '@dify/contracts/api/console/features/types.gen'
import type { Ref } from 'react'
import type { Edge, Node } from '@/app/components/workflow/types'
import { TooltipProvider } from '@langgenius/dify-ui/tooltip'
import { createRef, useImperativeHandle } from 'react'
import ReactFlow, { useReactFlow } from 'reactflow'
import { FeaturesProvider } from '@/app/components/base/features/context'
import {
  createEdge,
  createNode,
  createStartNode,
} from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowBrowserComponent } from '@/app/components/workflow/__tests__/workflow-browser-test-env'
import { CUSTOM_NODE } from '@/app/components/workflow/constants'
import DatasetsDetailProvider from '@/app/components/workflow/datasets-detail-store/provider'
import WorkflowChecklist from '@/app/components/workflow/header/checklist'
import codeDefault from '@/app/components/workflow/nodes/code/default'
import { consoleQuery } from '@/service/console'
import { appWorkflowQueryOptions } from '@/service/workflow-queries'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { installFakeApi } from '@/test/fake-api'
import { createWorkflowResponseFixture } from '@/test/fixtures/workflow-response'
import FeaturesTrigger from '../features-trigger'

function edgesForDepth(nodes: Node[], depth: number) {
  const [start, ...rest] = nodes
  return rest.map((node, index) =>
    createEdge({
      source: index < depth - 1 ? nodes[index]!.id : start!.id,
      target: node.id,
    }),
  )
}

function GraphControls({ ref }: { ref: Ref<{ setEdges: (edges: Edge[]) => void }> }) {
  const { setEdges } = useReactFlow()
  useImperativeHandle(ref, () => ({ setEdges }), [setEdges])
  return null
}

const nodeTypes = { [CUSTOM_NODE]: () => null }

async function renderDepthChecklist(plan: CloudPlan, depth: number) {
  const features = createFeaturesFixture({
    workflow_max_tree_depth: plan === 'sandbox' ? 30 : 100,
    billing: { subscription: { plan } },
  })
  onTestFinished(installFakeApi({ console: { features: { get: () => features } } }))
  const nodes = [
    createStartNode({ data: { variables: [] } }),
    ...Array.from({ length: 100 }, () =>
      createNode({ data: { ...codeDefault.defaultValue, code: 'def main(): return {}' } }),
    ),
  ]
  const { queryClient } = createConsoleQueryWrapper({
    appDslVersion: '0.6.0',
    systemFeatures: { deployment_edition: 'CLOUD' },
    features,
    workspacePermissionKeys: [],
  })
  queryClient.setQueryData(consoleQuery.workspaces.current.agentProviders.get.queryKey(), [])
  queryClient.setQueryData(
    appWorkflowQueryOptions('app-1').queryKey,
    createWorkflowResponseFixture(),
  )

  const graph = createRef<{ setEdges: (edges: Edge[]) => void }>()
  const screen = await renderWorkflowBrowserComponent(
    <TooltipProvider>
      <DatasetsDetailProvider nodes={nodes}>
        <FeaturesProvider>
          <WorkflowChecklist disabled={false} />
          <FeaturesTrigger />
        </FeaturesProvider>
      </DatasetsDetailProvider>
      <div className="h-12 w-full">
        <ReactFlow
          defaultNodes={nodes}
          defaultEdges={edgesForDepth(nodes, depth)}
          nodeTypes={nodeTypes}
        />
        <GraphControls ref={graph} />
      </div>
    </TooltipProvider>,
    { initialStoreState: { nodes }, queryClient },
  )
  return {
    screen,
    setDepth: (depth: number) => graph.current!.setEdges(edgesForDepth(nodes, depth)),
  }
}

it('opens the one Sandbox depth warning when publishing and updates it as the draft changes', async () => {
  const { screen, setDepth } = await renderDepthChecklist('sandbox', 31)
  await expect
    .element(screen.getByRole('button', { name: 'workflow.panel.checklist 1' }))
    .toBeVisible()
  await screen.getByRole('button', { name: 'workflow.common.publish' }).click()
  await screen.getByRole('button', { name: 'workflow.common.publishUpdate' }).click()

  const checklist = screen.getByRole('dialog', { name: 'workflow.panel.checklist(1)' })
  await expect.element(checklist).toBeVisible()
  await expect
    .element(checklist.getByRole('button', { name: 'common.operation.close' }))
    .toHaveFocus()
  await expect
    .element(checklist.getByText('workflow.panel.longestPath:{"depth":31,"limit":30}'))
    .toBeVisible()
  const upgradeCopy = checklist.getByText(
    'workflow.panel.longestPathOverLimitWithUpgrade:{"limit":30}',
  )
  await expect.element(upgradeCopy).toBeVisible()
  await expect.element(checklist.getByRole('link')).not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: 'workflow.common.publishUpdate' }))
    .not.toBeInTheDocument()

  setDepth(100)
  await expect
    .element(checklist.getByText('workflow.panel.longestPath:{"depth":100,"limit":30}'))
    .toBeVisible()
  await expect.element(upgradeCopy).toBeVisible()

  setDepth(101)
  await expect
    .element(checklist.getByText('workflow.panel.longestPath:{"depth":101,"limit":30}'))
    .toBeVisible()
  await expect.element(upgradeCopy).not.toBeInTheDocument()
  await expect
    .element(checklist.getByText('workflow.panel.longestPathOverLimit:{"limit":30}'))
    .toBeVisible()

  setDepth(30)
  await expect
    .element(
      screen
        .getByRole('dialog', { name: 'workflow.panel.checklist' })
        .getByText('workflow.panel.checklistResolved'),
    )
    .toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: 'workflow.panel.checklist 1' }))
    .not.toBeInTheDocument()
})

it.each(['professional', 'team'] as const)(
  'warns a %s workspace only above 100 nodes',
  async (plan) => {
    const { screen, setDepth } = await renderDepthChecklist(plan, 100)
    await screen.getByRole('button', { name: 'workflow.panel.checklist' }).click()
    await expect.element(screen.getByText('workflow.panel.checklistResolved')).toBeVisible()

    setDepth(101)
    const checklist = screen.getByRole('dialog', { name: 'workflow.panel.checklist(1)' })
    await expect
      .element(checklist.getByText('workflow.panel.longestPath:{"depth":101,"limit":100}'))
      .toBeVisible()
    await expect
      .element(checklist.getByText('workflow.panel.longestPathOverLimit:{"limit":100}'))
      .toBeVisible()
    await expect
      .element(checklist.getByText(/workflow\.panel\.longestPathOverLimitWithUpgrade/))
      .not.toBeInTheDocument()
  },
)
