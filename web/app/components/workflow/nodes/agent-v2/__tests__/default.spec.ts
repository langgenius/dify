// @vitest-environment node

import type { AgentV2NodeType } from '../types'
import { BlockEnum } from '@/app/components/workflow/types'
import { withSelectorKey } from '@/test/i18n-mock'
import nodeDefault from '../default'
import { isAgentV2NodeData } from '../types'

const t = withSelectorKey(
  vi.fn((key: string, options?: Record<string, unknown>) => {
    if (key === 'errorMsg.fieldRequired') {
      const field =
        typeof options?.field === 'string' || typeof options?.field === 'number'
          ? options.field
          : ''
      return `required:${field}`
    }

    if (key === 'nodes.agent.roster.label') return 'Agent'

    return key
  }),
  'workflow',
)

const createPayload = (overrides: Partial<AgentV2NodeType> = {}): AgentV2NodeType => ({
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

describe('agent/default', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('requires a roster agent id', () => {
    const result = nodeDefault.checkValid(
      createPayload({
        agent_binding: {
          binding_type: 'roster_agent',
          agent_id: '',
        },
      }),
      t,
    )

    expect(result).toEqual({
      isValid: false,
      errorMessage: 'required:Agent',
    })
  })

  it('requires a roster agent binding', () => {
    const result = nodeDefault.checkValid(createPayload({ agent_binding: undefined }), t)

    expect(result).toEqual({
      isValid: false,
      errorMessage: 'required:Agent',
    })
  })

  it('passes validation when a roster agent binding is selected', () => {
    const result = nodeDefault.checkValid(createPayload(), t)

    expect(result).toEqual({
      isValid: true,
      errorMessage: '',
    })
  })

  it.each([
    'sys.user_id',
    'sys.query',
    'sys.files',
    ' env . secret ',
    'conversation.state',
    'rag.shared.title',
    'current.value',
    'last_run.value',
    'error_message.text',
    '$output.text',
  ])('rejects a direct task reference to %s', (path) => {
    const payload = createPayload({ agent_task: `Review {{#source.report#}} for {{#${path}#}}` })
    expect(nodeDefault.checkValid(payload, t)).toEqual({
      isValid: false,
      errorMessage: 'nodes.agent.task.unsupportedVariables',
    })
  })

  // spec: agent-v2-workflow-execution/reference-system-variables-in-routes-only
  it('accepts repeated upstream outputs and keeps route conditions independent', () => {
    const payload = createPayload({
      agent_task: '{{#source.error_message#}} {{#source.error_message#}} {{#start.sys.files#}}',
      agent_output_routes: {
        enabled: true,
        routes: [
          { id: 'a', name: 'Match {{#sys.user_id#}}' },
          { id: 'b', name: 'Below {{#env.threshold#}}' },
        ],
      },
    })
    expect(nodeDefault.checkValid(payload, t).isValid).toBe(true)
  })

  it('requires complete inline agent binding', () => {
    const result = nodeDefault.checkValid(
      createPayload({
        agent_binding: {
          binding_type: 'inline_agent',
        },
      }),
      t,
    )

    expect(result).toEqual({
      isValid: false,
      errorMessage: 'required:Agent',
    })
  })

  it('passes validation for complete inline agent binding', () => {
    const result = nodeDefault.checkValid(
      createPayload({
        agent_binding: {
          binding_type: 'inline_agent',
          agent_id: 'inline-agent-1',
          current_snapshot_id: 'inline-snapshot-1',
        },
      }),
      t,
    )

    expect(result).toEqual({
      isValid: true,
      errorMessage: '',
    })
  })

  it('creates Agent v2 graph data by default', () => {
    expect(nodeDefault.defaultValue).toMatchObject({
      agent_binding: {
        binding_type: 'inline_agent',
      },
      agent_node_kind: 'dify_agent',
      version: '2',
    })
  })

  it.each([
    { enabled: false, conditions: [''], valid: true },
    { enabled: true, conditions: [], valid: false },
    { enabled: true, conditions: ['Accept'], valid: false },
    { enabled: true, conditions: ['Accept', ' '], valid: false },
    { enabled: true, conditions: ['Accept', 'Reject'], valid: true },
  ])('requires at least two complete routes when enabled: %j', ({ enabled, conditions, valid }) => {
    const result = nodeDefault.checkValid(
      createPayload({
        agent_output_routes: {
          enabled,
          routes: conditions.map((name, index) => ({ id: `route-${index}`, name })),
        },
      }),
      t,
    )

    expect(result.isValid).toBe(valid)
  })

  it('identifies version 2 agent data as Agent v2', () => {
    expect(isAgentV2NodeData(createPayload({ type: BlockEnum.Agent }))).toBe(true)
    const legacyAgent = {
      title: 'Agent',
      desc: '',
      type: BlockEnum.Agent,
      version: '2',
    }
    expect(isAgentV2NodeData(legacyAgent)).toBe(false)
  })
})
