import type { ReactNode } from 'react'
import type { AgentV2NodeType } from '../types'
import { screen } from '@testing-library/react'
import { renderWorkflowFlowComponent as renderWorkflowFlowComponentWithoutRouter } from '@/app/components/workflow/__tests__/workflow-test-env'
import { BlockEnum } from '@/app/components/workflow/types'
import { createHttpError } from '@/service/http-error'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { ErrorHandleTypeEnum } from '../../_base/components/error-handle/types'
import BaseNode from '../../_base/node'
import { AgentV2Node } from '../node'

const navigation = createTestNavigation({ url: '/app/app-1', params: { appId: 'app-1' } })
const renderWorkflowFlowComponent = createRouterTestRenderer(
  renderWorkflowFlowComponentWithoutRouter,
  navigation,
)

const { mockUseAgentRosterDetail } = vi.hoisted(() => ({
  mockUseAgentRosterDetail: vi.fn(),
}))

vi.mock('../../_base/components/setting-item', () => ({
  SettingItem: ({
    label,
    status,
    tooltip,
    children,
  }: {
    label: ReactNode
    status?: string
    tooltip?: string
    children?: ReactNode
  }) => (
    <div>
      {label}:{status || 'normal'}:{tooltip || ''}
      {children}
    </div>
  ),
}))

vi.mock('../hooks', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../hooks')>()),
  useAgentRosterDetail: (agentId?: string) => mockUseAgentRosterDetail(agentId),
  useCreateInlineAgentBinding: () => ({ createInlineAgentBinding: vi.fn() }),
}))

vi.mock('../../../hooks/use-tool-icon', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../hooks/use-tool-icon')>()),
  useToolIconSources: () => ({}),
}))

vi.mock('@/app/components/workflow/collaboration/hooks/use-collaboration', () => ({
  useCollaboration: () => ({ nodePanelPresence: {} }),
}))

const render: typeof renderWorkflowFlowComponent = (ui, options) => {
  const { queryClient } = createConsoleQueryWrapper({ appDslVersion: '0.6.0' })
  return renderWorkflowFlowComponent(ui, { ...options, queryClient })
}

const createData = (overrides: Partial<AgentV2NodeType> = {}): AgentV2NodeType => ({
  title: 'Agent',
  desc: '',
  type: BlockEnum.AgentV2,
  agent_binding: {
    binding_type: 'roster_agent',
    agent_id: 'agent-1',
  },
  agent_node_kind: 'dify_agent',
  version: '2',
  ...overrides,
})

describe('agent/node', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockUseAgentRosterDetail.mockImplementation((agentId?: string) => ({
      isPending: false,
      data: agentId
        ? {
            id: agentId,
            name: 'Nadia',
            description: 'Clarification Drafter',
            icon: 'N',
            icon_background: '#E9D7FE',
            icon_type: 'emoji',
          }
        : undefined,
    }))
  })

  it('renders the fixed inline setup name without waiting for the agent', () => {
    render(
      <AgentV2Node
        id="agent-node"
        data={createData({
          agent_binding: {
            binding_type: 'inline_agent',
            agent_id: 'inline-agent-1',
            current_snapshot_id: 'snapshot-1',
          },
        })}
      />,
    )

    expect(mockUseAgentRosterDetail).toHaveBeenCalledWith(undefined)
    expect(
      screen.getByText('workflowAgent.nodes.agent.roster.inlineSetup.name'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('workflowAgent.nodes.agent.roster.inlineSetup.type'),
    ).toBeInTheDocument()
  })

  it('draws a loading skeleton only while the roster agent loads', () => {
    mockUseAgentRosterDetail.mockReturnValue({ isPending: true, data: undefined })
    const { container, rerender } = render(<AgentV2Node id="agent-node" data={createData()} />)
    expect(container.querySelector('[data-dify-skeleton]')).toBeInTheDocument()

    mockUseAgentRosterDetail.mockReturnValue({ isPending: false, data: undefined })
    rerender(<AgentV2Node id="agent-node" data={createData()} />)
    expect(container.querySelector('[data-dify-skeleton]')).not.toBeInTheDocument()
  })

  it.each([
    { status: 403, label: 'unavailable', cached: true },
    { status: 404, label: 'unavailable', cached: false },
    { status: 503, label: 'loadFailed', cached: false },
  ])('shows $label after a $status roster lookup', ({ status, label, cached }) => {
    mockUseAgentRosterDetail.mockReturnValue({
      isPending: false,
      isError: true,
      error: createHttpError(new Response(null, { status })),
      data: cached ? { name: 'Private agent' } : undefined,
    })
    render(<AgentV2Node id="agent-node" data={createData()} />)

    expect(screen.getByText(`workflowAgent.nodes.agent.roster.${label}`)).toBeVisible()
    expect(screen.queryByText('Private agent')).not.toBeInTheDocument()
  })

  it('renders an error state when no roster agent is selected', () => {
    render(<AgentV2Node id="agent-node" data={createData({ agent_binding: undefined })} />)

    expect(screen.getByText(/workflow.nodes.agent.roster.label:error:/)).toHaveTextContent(
      'workflow.errorMsg.fieldRequired',
    )
  })

  it('switches the composed card between route handles and source while preserving the failure exit', () => {
    const data = createData({
      error_strategy: ErrorHandleTypeEnum.failBranch,
      agent_output_routes: {
        enabled: true,
        routes: [
          { id: 'accepted', name: 'Accepted' },
          { id: 'rejected', name: 'Rejected' },
        ],
      },
    })
    const card = (data: AgentV2NodeType) => (
      <BaseNode id="agent-node" data={data}>
        <AgentV2Node id="agent-node" data={data} />
      </BaseNode>
    )
    const { container, rerender } = render(card(data))
    // ReactFlow consumes these IDs to connect and restore workflow edges.
    const sourceHandles = () =>
      Array.from(container.querySelectorAll('.react-flow__handle.source'), (handle) =>
        handle.getAttribute('data-handleid'),
      ).sort((a, b) => (a ?? '').localeCompare(b ?? ''))

    expect(screen.getByText('Nadia')).toBeInTheDocument()
    expect(sourceHandles()).toEqual(['accepted', 'fail-branch', 'rejected'])
    rerender(
      card({
        ...data,
        agent_output_routes: { ...data.agent_output_routes!, enabled: false },
      }),
    )
    expect(sourceHandles()).toEqual(['fail-branch', 'source'])
  })
})
