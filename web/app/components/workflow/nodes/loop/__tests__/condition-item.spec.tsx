import type { Condition } from '../types'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ReactFlowProvider } from 'reactflow'
import { createEdge, createNode } from '@/app/components/workflow/__tests__/fixtures'
import {
  renderWorkflowComponent as render,
  renderWorkflowFlowComponent,
} from '@/app/components/workflow/__tests__/workflow-test-env'
import { VarKindType } from '@/app/components/workflow/nodes/_base/types'
import { BlockEnum, VarType } from '@/app/components/workflow/types'
import ConditionItem from '../components/condition-list/condition-item'
import ConditionWrap from '../components/condition-wrap'
import { ComparisonOperator, LogicalOperator } from '../types'

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'spec.schemaDefinitions.get': async () => [],
      'workspaces.current.tools.builtin.get': async () => [],
      'workspaces.current.tools.api.get': async () => [],
      'workspaces.current.tools.workflow.get': async () => [],
      'workspaces.current.tools.mcp.get': async () => [],
    }),
  }
})

const renderConditionItem = (condition: Condition, onUpdateCondition = vi.fn()) => {
  const result = render(
    <ReactFlowProvider>
      <ConditionItem
        conditionId={condition.id}
        condition={condition}
        onUpdateCondition={onUpdateCondition}
        nodeId="loop-node"
        availableNodes={[createNode({ id: 'source', data: { title: 'Source' } })]}
        numberVariables={[]}
        availableVars={[
          {
            nodeId: 'source',
            title: 'Source',
            vars: [{ variable: 'flag', type: VarType.boolean }],
          },
        ]}
      />
    </ReactFlowProvider>,
  )

  return { ...result, onUpdateCondition }
}

describe('ConditionItem', () => {
  it.each([
    { value: 'false', expected: 'false' },
    { value: 'true', expected: 'true' },
  ] as const)(
    'should render legacy boolean string $value as $expected',
    async ({ value, expected }) => {
      const user = userEvent.setup()
      const { onUpdateCondition } = renderConditionItem({
        id: 'condition-1',
        varType: VarType.boolean,
        variable_selector: ['source', 'flag'],
        comparison_operator: ComparisonOperator.is,
        value,
      })

      await user.click(screen.getByText(expected === 'true' ? 'True' : 'False'))
      expect(onUpdateCondition).not.toHaveBeenCalled()
      await user.click(screen.getByText(expected === 'true' ? 'False' : 'True'))
      expect(onUpdateCondition).toHaveBeenCalledWith(
        'condition-1',
        expect.objectContaining({ value: expected !== 'true' }),
      )
    },
  )

  it('should reset the value to boolean false when selecting a boolean variable', async () => {
    const user = userEvent.setup()
    const { onUpdateCondition } = renderConditionItem({
      id: 'condition-1',
      varType: VarType.string,
      variable_selector: ['source', 'text'],
      comparison_operator: ComparisonOperator.contains,
      value: '',
    })

    await user.click(screen.getByText('text'))
    await user.click(await screen.findByText('flag'))

    expect(onUpdateCondition).toHaveBeenCalledWith(
      'condition-1',
      expect.objectContaining({
        varType: VarType.boolean,
        variable_selector: ['source', 'flag'],
        comparison_operator: ComparisonOperator.is,
        value: false,
      }),
    )
  })

  it('uses the numeric editor and offers integer candidate variables for integer break conditions', async () => {
    const user = userEvent.setup()

    const onUpdateCondition = vi.fn()
    renderWorkflowFlowComponent(
      <ConditionWrap
        nodeId="loop-node"
        readOnly={false}
        logicalOperator={LogicalOperator.and}
        conditions={[
          {
            id: 'condition-int',
            varType: VarType.integer,
            variable_selector: ['code-1', 'page_number'],
            comparison_operator: ComparisonOperator.largerThan,
            numberVarType: VarKindType.variable,
            value: '',
          },
        ]}
        handleUpdateCondition={onUpdateCondition}
        availableNodes={[
          createNode({
            id: 'code-1',
            data: {
              title: 'Code Node',
              type: BlockEnum.Code,
              outputs: {
                page_number: { type: VarType.integer },
                max_pages: { type: VarType.integer },
              },
            },
          }),
        ]}
        availableVars={[
          {
            nodeId: 'code-1',
            title: 'Code Node',
            vars: [
              { variable: 'page_number', type: VarType.integer },
              { variable: 'max_pages', type: VarType.integer },
            ],
          },
        ]}
      />,
      {
        nodes: [
          createNode({
            id: 'code-1',
            data: {
              title: 'Code Node',
              type: BlockEnum.Code,
              outputs: {
                page_number: { type: VarType.integer },
                max_pages: { type: VarType.integer },
              },
            },
          }),
          createNode({ id: 'loop-node', data: { title: 'Loop', type: BlockEnum.Loop } }),
        ],
        edges: [createEdge({ source: 'code-1', target: 'loop-node' })],
      },
    )

    await user.click(screen.getByText('workflowLogic.nodes.ifElse.selectVariable'))
    await user.click(await screen.findByText('max_pages'))
    expect(onUpdateCondition).toHaveBeenCalledWith(
      'condition-int',
      expect.objectContaining({ value: '{{#code-1.max_pages#}}' }),
    )
  })
})
