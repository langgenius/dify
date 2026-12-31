import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createNodeTracing } from '@/app/components/workflow/__tests__/fixtures'
import { BlockEnum, NodeRunningStatus } from '@/app/components/workflow/types'
import { renderWithConsoleQuery as render } from '@/test/console/render'
import { getHoveredParallelId } from '../get-hovered-parallel-id'
import TracingList from '../tracing-list'
import TracingPanel from '../tracing-panel'

it('should render total workflow elapsed time when provided', () => {
  render(<TracingPanel list={[]} totalElapsedTime={12.5} />)

  expect(screen.getByText('runLog.tracing.totalTime')).toBeInTheDocument()
  expect(screen.getByText('12.500s')).toBeInTheDocument()
  expect(screen.getByText('runLog.tracing.totalTimeTip')).toBeInTheDocument()
})

it('formats parallel branches and supports keyboard collapse without bubbling to its parent', async () => {
  const user = userEvent.setup()
  const parentClick = vi.fn()
  const { container } = render(
    <TracingPanel
      list={[
        createNodeTracing({
          node_id: 'first',
          title: 'First',
          parallel_id: 'parallel',
          parallel_start_node_id: 'first',
        }),
        createNodeTracing({
          node_id: 'child',
          title: 'Child',
          parallel_id: 'parallel',
          parallel_start_node_id: 'first',
          index: 1,
        }),
        createNodeTracing({ node_id: 'end', title: 'End', index: 2 }),
      ]}
      hideNodeInfo
      hideNodeProcessDetail
    />,
  )
  container.addEventListener('click', parentClick)
  expect(screen.getByText('workflow.common.branch-1-A')).toBeInTheDocument()
  const toggle = screen.getByRole('button', { name: 'workflow.common.parallel-1', expanded: true })
  expect(screen.getByText('Child')).toBeVisible()
  expect(screen.queryByRole('button', { name: /Child/ })).not.toBeInTheDocument()
  toggle.focus()
  await user.keyboard('{Enter}')
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  expect(screen.getByText('Child')).not.toBeVisible()
  expect(screen.getByText('End')).toBeVisible()
  await user.keyboard(' ')
  expect(screen.getByText('Child')).toBeVisible()
  expect(parentClick).not.toHaveBeenCalled()
})

it('opens real retry details and returns to the trace', async () => {
  const user = userEvent.setup()
  render(
    <TracingPanel
      list={[
        createNodeTracing({
          id: 'attempt-1',
          node_id: 'code',
          title: 'Attempt',
          status: NodeRunningStatus.Retry,
          error: 'Temporary error',
        }),
        createNodeTracing({
          id: 'finished',
          node_id: 'code',
          title: 'Completed code',
          status: NodeRunningStatus.Succeeded,
          index: 1,
        }),
      ]}
    />,
  )
  await user.click(screen.getByRole('button', { name: /Completed code/ }))
  await user.click(
    screen.getByRole('button', { name: 'workflow.nodes.common.retry.retriesLabel 1' }),
  )
  expect(screen.queryByText('Completed code')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: /workflow.nodes.common.retry.retry 1/ }))
  expect(screen.getByText('Temporary error')).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'workflow.singleRun.back' }))
  expect(screen.getByText('Completed code')).toBeVisible()
})

it('preserves parallel-group collapse state across iteration and retry detail navigation', async () => {
  const user = userEvent.setup()
  render(
    <TracingPanel
      list={[
        createNodeTracing({
          id: 'parallel-first',
          node_id: 'first',
          title: 'First',
          parallel_id: 'parallel',
          parallel_start_node_id: 'first',
          index: 0,
        }),
        createNodeTracing({
          id: 'parallel-child',
          node_id: 'child',
          title: 'Child',
          parallel_id: 'parallel',
          parallel_start_node_id: 'first',
          index: 1,
        }),
        createNodeTracing({
          id: 'iter-1',
          node_id: 'iter-node',
          title: 'Batch Iteration',
          node_type: BlockEnum.Iteration,
          status: NodeRunningStatus.Succeeded,
          index: 2,
          execution_metadata: {
            total_tokens: 0,
            total_price: 0,
            currency: 'USD',
            iteration_duration_map: { 0: 1 },
          },
        }),
        createNodeTracing({
          id: 'iter-child-1',
          node_id: 'iter-step',
          title: 'Iteration Step',
          status: NodeRunningStatus.Succeeded,
          index: 3,
          execution_metadata: {
            total_tokens: 0,
            total_price: 0,
            currency: 'USD',
            iteration_id: 'iter-node',
            iteration_index: 0,
          },
        }),
        createNodeTracing({
          id: 'retry-attempt-1',
          node_id: 'retry-code',
          title: 'Retry Attempt',
          status: NodeRunningStatus.Retry,
          error: 'Temporary error',
          index: 4,
        }),
        createNodeTracing({
          id: 'retry-finished',
          node_id: 'retry-code',
          title: 'Retried Code',
          status: NodeRunningStatus.Succeeded,
          index: 5,
        }),
      ]}
    />,
  )

  const toggle = screen.getByRole('button', { name: 'workflow.common.parallel-1', expanded: true })
  expect(screen.getByText('Child')).toBeVisible()

  await user.click(toggle)
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  expect(screen.getByText('Child')).not.toBeVisible()

  await user.click(screen.getByRole('button', { name: /Batch Iteration/ }))
  await user.click(
    screen.getByRole('button', { name: /workflowLogic\.nodes\.iteration\.iterations/ }),
  )
  expect(
    screen.queryByRole('button', { name: 'workflow.common.parallel-1' }),
  ).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'workflow.singleRun.back' }))

  expect(screen.getByRole('button', { name: 'workflow.common.parallel-1' })).toHaveAttribute(
    'aria-expanded',
    'false',
  )
  expect(screen.getByText('Child')).not.toBeVisible()

  await user.click(screen.getByRole('button', { name: /Retried Code/ }))
  await user.click(
    screen.getByRole('button', { name: 'workflow.nodes.common.retry.retriesLabel 1' }),
  )
  expect(
    screen.queryByRole('button', { name: 'workflow.common.parallel-1' }),
  ).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'workflow.singleRun.back' }))

  expect(screen.getByRole('button', { name: 'workflow.common.parallel-1' })).toHaveAttribute(
    'aria-expanded',
    'false',
  )
  expect(screen.getByText('Child')).not.toBeVisible()
})

it('supports uncontrolled parallel collapse when TracingList is rendered standalone', async () => {
  const user = userEvent.setup()
  render(
    <TracingList
      list={[
        createNodeTracing({
          id: 'parallel-first',
          node_id: 'first',
          title: 'First',
          parallel_id: 'parallel',
          parallel_start_node_id: 'first',
          index: 0,
        }),
        createNodeTracing({
          id: 'parallel-child',
          node_id: 'child',
          title: 'Child',
          parallel_id: 'parallel',
          parallel_start_node_id: 'first',
          index: 1,
        }),
      ]}
    />,
  )

  const toggle = screen.getByRole('button', { name: 'workflow.common.parallel-1', expanded: true })
  expect(screen.getByText('Child')).toBeVisible()

  await user.click(toggle)
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  expect(screen.getByText('Child')).not.toBeVisible()

  await user.click(toggle)
  expect(toggle).toHaveAttribute('aria-expanded', 'true')
  expect(screen.getByText('Child')).toBeVisible()
})

it('should resolve hovered parallel ids from related targets', () => {
  const sameParallelTarget = document.createElement('div')
  sameParallelTarget.setAttribute('data-parallel-id', 'parallel-1')
  document.body.appendChild(sameParallelTarget)

  const nestedChild = document.createElement('span')
  sameParallelTarget.appendChild(nestedChild)

  const unrelatedTarget = document.createElement('div')

  expect(getHoveredParallelId(nestedChild)).toBe('parallel-1')
  expect(getHoveredParallelId(unrelatedTarget)).toBeNull()
  expect(getHoveredParallelId(null)).toBeNull()

  sameParallelTarget.remove()
})
