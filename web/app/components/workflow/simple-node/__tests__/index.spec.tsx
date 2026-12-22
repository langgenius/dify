import type { CommonNodeType } from '../../types'
import { renderWorkflowComponent } from '../../__tests__/workflow-test-env'
import { BlockEnum, NodeRunningStatus } from '../../types'
import SimpleNode from '../index'

const control = vi.fn()
const handle = vi.fn()
// Controls and connection handles have independent interaction coverage.
vi.mock('@/app/components/workflow/nodes/_base/components/node-control', () => ({
  default: (props: { id: string }) => {
    control(props)
    return null
  },
}))
vi.mock('@/app/components/workflow/nodes/_base/components/node-handle', () => ({
  NodeTargetHandle: (props: { id: string; handleId: string }) => {
    handle(props)
    return null
  },
}))

function renderSimpleNode({
  readOnly,
  candidate,
  status,
}: {
  readOnly: boolean
  candidate: boolean
  status?: NodeRunningStatus
}) {
  const data: CommonNodeType = {
    title: 'Answer',
    desc: '',
    type: BlockEnum.Answer,
    _isCandidate: candidate,
    _runningStatus: status,
  }
  renderWorkflowComponent(<SimpleNode id="simple-node" data={data} />, {
    initialStoreState: { canvasReadOnly: readOnly },
  })
}

it('exposes controls and connection handle for an editable node', () => {
  renderSimpleNode({ readOnly: false, candidate: false, status: undefined })
  expect(control).toHaveBeenCalledWith(expect.objectContaining({ id: 'simple-node' }))
  expect(handle).toHaveBeenCalledWith(
    expect.objectContaining({ id: 'simple-node', handleId: 'target' }),
  )
})

it.each([
  { name: 'running', readOnly: false, candidate: false, status: NodeRunningStatus.Running },
  { name: 'readonly', readOnly: true, candidate: false, status: undefined },
])('hides controls while keeping connection handle for a $name node', (scenario) => {
  renderSimpleNode(scenario)
  expect(control).not.toHaveBeenCalled()
  expect(handle).toHaveBeenCalledWith(
    expect.objectContaining({ id: 'simple-node', handleId: 'target' }),
  )
})

it('hides controls and connection handle for a candidate node', () => {
  renderSimpleNode({ readOnly: false, candidate: true, status: undefined })
  expect(control).not.toHaveBeenCalled()
  expect(handle).not.toHaveBeenCalled()
})
