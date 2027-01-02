import type { LLMock } from '@copilotkit/aimock'
import type { SyncDraftWorkflowPayload } from '@dify/contracts/api/console/apps/types.gen'
import type { Response } from '@playwright/test'
import type { startGatedModel } from './gated-model.ts'
import { randomUUID } from 'node:crypto'
import { fakeModel } from './fake-model.ts'
import { roundFirstToken } from './gated-model.ts'

export type AnswerContainer = 'Loop' | 'Iteration'
export type AnswerTemplate = 'simple' | 'skipped outer value'

/** Script unique selected content with a separately gated first frame and tail. */
export function scriptContainerReplies(server: LLMock) {
  for (const round of [0, 1, 2]) {
    const firstToken = roundFirstToken(round)
    server.prependFixture({
      match: { userMessage: `container-stream:producer:${round}` },
      response: { content: `${firstToken} tail` },
      chunkSize: firstToken.length,
      latency: 0,
    })
  }
}

export type ContainerAnswerStreamingScenario = {
  container: AnswerContainer
  model: Awaited<ReturnType<typeof startGatedModel>>
  capture: { response?: Response }
}

/** Build a published-chat fixture using ordinary nodes and a real model-plugin boundary. */
export function containerAnswerDraft(
  container: AnswerContainer,
  template: AnswerTemplate,
): SyncDraftWorkflowPayload {
  const isLoop = container === 'Loop'
  const skipsOuterValue = template === 'skipped outer value'
  const round = isLoop ? '{{#repeat.counter#}}' : '{{#repeat.item#}}'
  const node = (id: string, data: Record<string, unknown>, child = false) => ({
    id,
    type: 'custom',
    position: { x: 100, y: 100 },
    ...(child ? { parentId: 'repeat' } : {}),
    data: {
      id,
      title: id,
      ...data,
      ...(child
        ? {
            container_id: 'repeat',
            ...(isLoop
              ? { isInLoop: true, loop_id: 'repeat' }
              : { isInIteration: true, iteration_id: 'repeat' }),
          }
        : {}),
    },
  })
  const llm = (id: string) =>
    node(
      id,
      {
        type: 'llm',
        model: { ...fakeModel, mode: 'chat', completion_params: { temperature: 0 } },
        prompt_template: [{ role: 'user', text: `{{#sys.query#}}:${id}:${round}` }],
        context: { enabled: false, variable_selector: [] },
        vision: { enabled: false },
      },
      true,
    )
  const connections = [
    ...(skipsOuterValue
      ? [
          ['start', 'choose-outer-value'],
          ['choose-outer-value', 'outer-value', 'true'],
          ['choose-outer-value', 'repeat', 'false'],
          ['outer-value', 'repeat'],
        ]
      : [['start', 'repeat']]),
    ['repeat', 'root-answer'],
    ['body-start', 'producer'],
    ['producer', 'child-answer'],
    ...(isLoop ? [['child-answer', 'advance']] : []),
  ]
  return {
    graph: {
      nodes: [
        node('start', { type: 'start', variables: [] }),
        ...(skipsOuterValue
          ? [
              node('choose-outer-value', {
                type: 'if-else',
                cases: [
                  {
                    case_id: 'true',
                    logical_operator: 'and',
                    conditions: [
                      {
                        id: 'unselected-branch',
                        variable_selector: ['sys', 'query'],
                        comparison_operator: 'is',
                        value: 'take-the-unused-branch',
                        varType: 'string',
                      },
                    ],
                  },
                ],
              }),
              node('outer-value', {
                type: 'template-transform',
                template: 'unselected-outer',
                variables: [],
              }),
            ]
          : []),
        node('repeat', {
          type: isLoop ? 'loop' : 'iteration',
          start_node_id: 'body-start',
          error_handle_mode: 'terminated',
          ...(isLoop
            ? {
                loop_count: 3,
                break_conditions: [],
                logical_operator: 'and',
                loop_variables: [
                  { label: 'counter', var_type: 'number', value_type: 'constant', value: 0 },
                ],
              }
            : {
                iterator_selector: ['conversation', 'rounds'],
                output_selector: ['child-answer', 'answer'],
                output_type: 'array[string]',
                is_parallel: false,
                flatten_output: false,
              }),
        }),
        node('body-start', { type: isLoop ? 'loop-start' : 'iteration-start' }, true),
        llm('producer'),
        node(
          'child-answer',
          {
            type: 'answer',
            answer: `result: {{#producer.text#}}${skipsOuterValue ? '{{#outer-value.output#}}' : ''};\n`,
          },
          true,
        ),
        ...(isLoop
          ? [
              node(
                'advance',
                {
                  type: 'assigner',
                  version: '2',
                  items: [
                    {
                      variable_selector: ['repeat', 'counter'],
                      input_type: 'constant',
                      operation: '+=',
                      value: 1,
                    },
                  ],
                },
                true,
              ),
            ]
          : []),
        node('root-answer', { type: 'answer', answer: 'done' }),
      ],
      edges: connections.map(([source, target, sourceHandle = 'source']) => ({
        id: `${source}-${target}`,
        type: 'custom',
        source,
        target,
        sourceHandle,
        targetHandle: 'target',
      })),
      viewport: { x: 0, y: 0, zoom: 1 },
    },
    features: {},
    conversation_variables: [
      {
        id: randomUUID(),
        name: 'rounds',
        selector: ['conversation', 'rounds'],
        value: [0, 1, 2],
        value_type: 'array[number]',
        description: '',
      },
    ],
  }
}
