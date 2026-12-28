// @vitest-environment node

import type { AgentV2NodeType } from '../types'
import { BlockEnum, InputVarType } from '@/app/components/workflow/types'
import getAgentV2SingleRunFormParams from '../use-single-run-form-params'

describe('Agent V2 single-run form dependencies', () => {
  // spec: agent-v2-workflow-execution/reference-system-variables-in-routes-only
  it.each([true, false])('reads task markers and enabled route conditions (%s)', (enabled) => {
    const payload: AgentV2NodeType = {
      type: BlockEnum.Agent,
      agent_node_kind: 'dify_agent',
      version: '2',
      title: 'Agent',
      desc: '',
      agent_task: [
        '{{# producer . report . summary #}}',
        '{{#1794973025371.sys.files#}}',
        '{{#sys.user_id#}} {{#sys.query#}} {{#sys.files#}} {{#env.secret#}} {{#conversation.state#}} {{#rag.result#}}',
        '{{#current.value#}} {{#last_run.value#}} {{#error_message.text#}} {{#$output.text#}}',
        '{{#single#}} [§node_output:old.output:LEGACY§]',
      ].join(' '),
      agent_output_routes: {
        enabled,
        routes: [
          { id: 'one', name: 'Use {{#producer.report.summary#}} for {{#sys.query#}}' },
          { id: 'two', name: '{{#env.threshold#}} {{#invalid.-field#}} {{# ignored.field #}}' },
        ],
      },
    }
    const getInputVarsFromSelectors = vi.fn(() => [
      {
        label: 'Summary',
        variable: '#producer.report.summary#',
        type: InputVarType.textInput,
        required: true,
      },
    ])

    const result = getAgentV2SingleRunFormParams({
      payload,
      getInputVarsFromSelectors,
      runInputData: {},
      setRunInputData: vi.fn(),
    })

    expect(getInputVarsFromSelectors).toHaveBeenCalledExactlyOnceWith(
      [
        ['producer', 'report', 'summary'],
        ['1794973025371', 'sys', 'files'],
        ...(enabled
          ? [
              ['producer', 'report', 'summary'],
              ['sys', 'query'],
              ['env', 'threshold'],
            ]
          : []),
      ],
      true,
    )
    expect(result.getDependentVars()).toEqual([['producer', 'report', 'summary']])
  })
})
