import type { Edge, Node } from '../../types'
import { TooltipProvider } from '@langgenius/dify-ui/tooltip'
import ReactFlow, { MiniMap } from 'reactflow'
import { page } from 'vite-plus/test/browser'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { renderWorkflowBrowserComponent } from '../../__tests__/workflow-browser-test-env'
import { ComparisonOperator } from '../../nodes/if-else/types'
import { CUSTOM_NOTE_NODE } from '../../note-node/constants'
import { BlockEnum, VarType } from '../../types'
import SchematicOverviewEntry from '../schematic-overview-entry'

const sampleNodes: Node[] = [
  {
    id: 'start-1',
    type: 'custom',
    position: { x: 40, y: 120 },
    data: {
      type: BlockEnum.Start,
      title: 'User Request',
      desc: 'Noisy config description that should not appear',
    },
  },
  {
    id: 'if-1',
    type: 'custom',
    position: { x: 380, y: 40 },
    data: {
      type: BlockEnum.IfElse,
      title: 'Route Query',
      desc: '',
      cases: [
        {
          case_id: 'case-vip',
          logical_operator: 'and',
          conditions: [
            {
              id: 'cond-1',
              varType: VarType.string,
              variable_selector: ['start-1', 'tier'],
              comparison_operator: ComparisonOperator.equal,
              value: 'vip',
            },
          ],
        },
      ],
    },
  },
  {
    id: 'llm-1',
    type: 'custom',
    position: { x: 760, y: 10 },
    data: {
      type: BlockEnum.LLM,
      title: 'VIP Responder',
      desc: '',
    },
  },
  {
    id: 'iter-1',
    type: 'custom',
    position: { x: 760, y: 260 },
    data: {
      type: BlockEnum.Iteration,
      title: 'Batch Analyzer',
      desc: '',
    },
  },
  {
    id: 'iter-start',
    type: 'custom-iteration-start',
    parentId: 'iter-1',
    position: { x: 20, y: 20 },
    data: {
      type: BlockEnum.IterationStart,
      title: 'Start',
      desc: '',
      isInIteration: true,
      iteration_id: 'iter-1',
    },
  },
  {
    id: 'iter-code',
    type: 'custom',
    parentId: 'iter-1',
    position: { x: 200, y: 20 },
    data: {
      type: BlockEnum.Code,
      title: 'Parse Item',
      desc: '',
      isInIteration: true,
      iteration_id: 'iter-1',
    },
  },
  {
    id: 'note-1',
    type: CUSTOM_NOTE_NODE,
    position: { x: 100, y: 400 },
    data: {
      type: BlockEnum.Start,
      title: 'Hidden Sticky Note',
      desc: '',
    },
  },
] as Node[]

const sampleEdges: Edge[] = [
  {
    id: 'e-start-if',
    source: 'start-1',
    target: 'if-1',
    sourceHandle: 'source',
    targetHandle: 'target',
    data: { sourceType: BlockEnum.Start, targetType: BlockEnum.IfElse },
  },
  {
    id: 'e-if-llm',
    source: 'if-1',
    target: 'llm-1',
    sourceHandle: 'case-vip',
    targetHandle: 'target',
    data: { sourceType: BlockEnum.IfElse, targetType: BlockEnum.LLM },
  },
  {
    id: 'e-if-iter',
    source: 'if-1',
    target: 'iter-1',
    sourceHandle: 'false',
    targetHandle: 'target',
    data: { sourceType: BlockEnum.IfElse, targetType: BlockEnum.Iteration },
  },
  {
    id: 'e-iter-inner',
    source: 'iter-start',
    target: 'iter-code',
    sourceHandle: 'source',
    targetHandle: 'target',
    data: {
      sourceType: BlockEnum.IterationStart,
      targetType: BlockEnum.Code,
      isInIteration: true,
      iteration_id: 'iter-1',
    },
  },
] as Edge[]

async function renderSchematicEntry() {
  await page.viewport(1280, 800)
  return renderWorkflowBrowserComponent(
    <TooltipProvider>
      <div className="relative h-160 w-240">
        <ReactFlow defaultNodes={sampleNodes} defaultEdges={sampleEdges}>
          <div className="relative size-full">
            <SchematicOverviewEntry>
              <MiniMap style={{ width: 102, height: 72 }} />
            </SchematicOverviewEntry>
          </div>
        </ReactFlow>
      </div>
    </TooltipProvider>,
  )
}

beforeEach(() => {
  onTestFinished(guardUnexpectedFetch())
})

it('opens the uniform grid schematic modal by clicking the minimap, shows branch pills, drills into containers, and locates nodes', async () => {
  const selectListener = vi.fn()
  document.addEventListener('workflow:select-node', selectListener)
  onTestFinished(() => document.removeEventListener('workflow:select-node', selectListener))

  const screen = await renderSchematicEntry()

  // No extra corner icon button is overlaid on the minimap
  await expect
    .element(screen.getByRole('button', { name: 'Flow Overview' }))
    .not.toBeInTheDocument()

  // Open schematic modal directly by clicking the minimap surface
  await screen.getByTestId('schematic-minimap-entry').click({ position: { x: 20, y: 40 } })
  const dialog = screen.getByRole('dialog', { name: 'Workflow Schematic Overview' })
  await expect.element(dialog).toBeVisible()

  // Renders clean uniform top-level nodes without sticky notes or noisy descriptions
  await expect.element(dialog.getByText('User Request')).toBeVisible()
  await expect.element(dialog.getByText('Route Query')).toBeVisible()
  await expect.element(dialog.getByText('VIP Responder')).toBeVisible()
  await expect.element(dialog.getByText('Batch Analyzer')).toBeVisible()
  await expect.element(dialog.getByText('Hidden Sticky Note')).not.toBeInTheDocument()
  await expect
    .element(dialog.getByText('Noisy config description that should not appear'))
    .not.toBeInTheDocument()

  // Branch pills stay concise (IF / ELSE) on wires, and full condition details show on hover
  const ifPill = dialog.getByText('IF', { exact: true })
  await expect.element(ifPill).toBeVisible()
  await expect.element(dialog.getByText('ELSE', { exact: true })).toBeVisible()
  await expect.element(dialog.getByText('IF: User Request.tier = vip')).not.toBeInTheDocument()
  await ifPill.hover()
  await expect.element(dialog.getByText('IF: User Request.tier = vip')).toBeVisible()

  // All rendered node cards share identical uniform dimensions on the real DOM
  const nodeWrappers = Array.from(
    dialog.element().querySelectorAll<HTMLElement>('[data-schematic-node]'),
  )
  expect(nodeWrappers.length).toBe(4)
  const firstRect = nodeWrappers[0]!.getBoundingClientRect()
  for (const wrapper of nodeWrappers) {
    const rect = wrapper.getBoundingClientRect()
    expect(Math.abs(rect.width - firstRect.width)).toBeLessThan(1)
    expect(Math.abs(rect.height - firstRect.height)).toBeLessThan(1)
  }

  // Hovering a container node shows the live miniature inner-flow preview
  const containerButton = dialog.getByRole('button', { name: /Batch Analyzer/ })
  await containerButton.hover()
  await expect.element(dialog.getByText('Click container to drill into inner flow')).toBeVisible()

  // Clicking the container drills down into its internal workflow with breadcrumbs
  await containerButton.click()
  await expect.element(dialog.getByText('Parse Item')).toBeVisible()
  await expect.element(dialog.getByRole('button', { name: 'Main Flow' })).toBeVisible()

  // Clicking root breadcrumb returns to main flow
  await dialog.getByRole('button', { name: 'Main Flow' }).click()
  await expect.element(dialog.getByText('VIP Responder')).toBeVisible()

  // Selecting a regular node and clicking "Locate on canvas" closes the modal and dispatches selection
  await dialog.getByRole('button', { name: /VIP Responder/ }).click()
  await dialog.getByRole('button', { name: 'Locate on canvas' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  expect(selectListener).toHaveBeenCalledTimes(1)
  const selectEvent = selectListener.mock.calls[0]?.[0] as CustomEvent | undefined
  expect(selectEvent?.detail).toMatchObject({
    nodeId: 'llm-1',
    focus: true,
  })
})
