import type { ReplacementModel } from './plan'
import type { ModelParameterRule } from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { ModelConfig, Node } from '@/app/components/workflow/types'
import { ModelFeatureEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { ReasoningModeType } from '@/app/components/workflow/nodes/parameter-extractor/types'
import { BlockEnum, PromptRole } from '@/app/components/workflow/types'
import { getBatchModelCandidates, planBatchModelReplacement } from './plan'

const source: ModelConfig = {
  provider: 'openai',
  name: 'old-model',
  mode: 'chat',
  completion_params: { temperature: 0.7, max_tokens: 4096 },
}
const target: ReplacementModel = { provider: 'anthropic', name: 'new-model', mode: 'chat' }
const rules: ModelParameterRule[] = [
  {
    name: 'temperature',
    label: { en_US: 'Temperature', zh_Hans: '温度' },
    type: 'float',
    required: false,
    min: 0,
    max: 1,
  },
]

const makeNode = (id: string, type: BlockEnum, overrides: Record<string, unknown> = {}): Node => ({
  id,
  position: { x: 0, y: 0 },
  data: { type, title: id, desc: '', model: source, ...overrides } as Node['data'],
})

describe('getBatchModelCandidates', () => {
  it('finds configured static models in all supported node types, including nested nodes', () => {
    const nodes = [
      makeNode('llm', BlockEnum.LLM),
      makeNode('classifier', BlockEnum.QuestionClassifier),
      { ...makeNode('extractor', BlockEnum.ParameterExtractor), parentId: 'iteration' },
      makeNode('agent', BlockEnum.Agent),
      makeNode('environment-model', BlockEnum.LLM, { model_selector: ['env', 'model'] }),
      makeNode('unset-environment-model', BlockEnum.LLM, { model_selector: [] }),
      makeNode('unconfigured', BlockEnum.QuestionClassifier, { model: undefined }),
    ]

    expect(getBatchModelCandidates(nodes).map(({ id }) => id)).toEqual([
      'llm',
      'classifier',
      'extractor',
    ])
  })
})

describe('planBatchModelReplacement', () => {
  it('plans one replacement per selected node across different source models', () => {
    const nodes = [
      makeNode('llm', BlockEnum.LLM),
      makeNode('classifier', BlockEnum.QuestionClassifier, {
        model: {
          provider: 'another-provider',
          name: source.name,
          mode: 'chat',
          completion_params: { temperature: 0.2, stop: ['END'] },
        },
      }),
      makeNode('unselected', BlockEnum.ParameterExtractor),
    ]

    const { replacements, skipped } = planBatchModelReplacement(
      nodes,
      new Set(['llm', 'classifier']),
      target,
      rules,
    )

    expect([...replacements]).toEqual([
      [
        'llm',
        {
          model: { ...target, completion_params: { temperature: 0.7 } },
          removedParameters: ['max_tokens'],
        },
      ],
      [
        'classifier',
        {
          model: { ...target, completion_params: { temperature: 0.2, stop: ['END'] } },
          removedParameters: [],
        },
      ],
    ])
    expect(skipped.size).toBe(0)
  })

  it('reports why each selected node already uses the model or requires an incompatible capability', () => {
    const nodes = [
      makeNode('same', BlockEnum.LLM, { model: { ...source, ...target } }),
      makeNode('completion', BlockEnum.LLM, { model: { ...source, mode: 'completion' } }),
      makeNode('legacy-completion', BlockEnum.LLM, {
        model: { ...source, mode: '' },
        prompt_template: { role: PromptRole.user, text: 'Keep me' },
      }),
      makeNode('vision', BlockEnum.QuestionClassifier, { vision: { enabled: true } }),
      makeNode('structured', BlockEnum.LLM, { structured_output_enabled: true }),
      makeNode('function-call', BlockEnum.ParameterExtractor, {
        reasoning_mode: ReasoningModeType.functionCall,
      }),
    ]

    const { replacements, skipped } = planBatchModelReplacement(
      nodes,
      new Set(nodes.map(({ id }) => id)),
      target,
      rules,
    )

    expect(replacements.size).toBe(0)
    expect(Object.fromEntries(skipped)).toEqual({
      same: 'sameModel',
      completion: 'modelMode',
      'legacy-completion': 'modelMode',
      vision: 'vision',
      structured: 'structuredOutput',
      'function-call': 'functionCalling',
    })
  })

  it('allows those configurations when the replacement supports their capabilities', () => {
    const nodes = [
      makeNode('vision-structured', BlockEnum.LLM, {
        vision: { enabled: true },
        structured_output_enabled: true,
      }),
      makeNode('function-call', BlockEnum.ParameterExtractor, {
        reasoning_mode: ReasoningModeType.functionCall,
      }),
    ]

    const { replacements, skipped } = planBatchModelReplacement(
      nodes,
      new Set(nodes.map(({ id }) => id)),
      {
        ...target,
        features: [
          ModelFeatureEnum.vision,
          ModelFeatureEnum.StructuredOutput,
          ModelFeatureEnum.toolCall,
        ],
      },
      rules,
    )

    expect([...replacements.keys()]).toEqual(['vision-structured', 'function-call'])
    expect(skipped.size).toBe(0)
  })
})
