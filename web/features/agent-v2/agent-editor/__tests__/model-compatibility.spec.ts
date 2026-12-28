// @vitest-environment node

import type {
  ProviderModelWithStatusEntity,
  ProviderWithModelsResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import {
  ConfigurationMethodEnum,
  ModelFeatureEnum,
  ModelStatusEnum,
  ModelTypeEnum,
} from '@/app/components/header/account-setting/model-provider-page/declarations'
import { isAgentCompatibleModel, isAgentSuggestedModel } from '../model-compatibility'

const createModel = (provider: string): ProviderWithModelsResponse => ({
  tenant_id: 'test-workspace',
  provider,
  icon_small: { en_US: '', zh_Hans: '' },
  label: { en_US: provider, zh_Hans: provider },
  models: [],
  status: ModelStatusEnum.active,
})

const createModelItem = (
  model: string,
  overrides: Partial<ProviderModelWithStatusEntity> = {},
): ProviderModelWithStatusEntity => ({
  model,
  label: { en_US: model, zh_Hans: model },
  model_type: ModelTypeEnum.textGeneration,
  fetch_from: ConfigurationMethodEnum.predefinedModel,
  status: ModelStatusEnum.active,
  model_properties: {},
  load_balancing_enabled: false,
  ...overrides,
})

const createModelItemWithLabel = (
  model: string,
  label: string,
  overrides: Partial<ProviderModelWithStatusEntity> = {},
): ProviderModelWithStatusEntity =>
  createModelItem(model, {
    label: { en_US: label, zh_Hans: label },
    ...overrides,
  })

describe('isAgentCompatibleModel', () => {
  it('should reject configured GPT models below the Agent-compatible baseline', () => {
    const provider = createModel('any-provider')

    expect(isAgentCompatibleModel(provider, createModelItem('gpt-4o-mini'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('chatgpt-4o-latest'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('gpt-4.1-mini'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('gpt-4.1-nano'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('gpt-5'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('gpt-5-pro'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('gpt-5.1'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('gpt-5.2'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('gpt-5-mini'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('gpt-5-nano'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('gpt-5-chat'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('gpt-4o'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('gpt-4.1'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('gpt-4'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('gpt-4-turbo'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('gpt-4-vision-preview'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('gpt-3.5-turbo-16k'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('o1'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('o1-preview'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('o3-mini'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('o3'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('o4-mini'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('o4'))).toBe(false)
  })

  it('should allow models that are not in the blacklist', () => {
    expect(isAgentCompatibleModel(createModel('any-provider'), createModelItem('gpt-5.5'))).toBe(
      true,
    )
    expect(
      isAgentCompatibleModel(createModel('any-provider'), createModelItem('other-model')),
    ).toBe(true)
  })

  it('should reject specifically configured models that do not meet the Agent baseline', () => {
    const provider = createModel('any-provider')

    expect(isAgentCompatibleModel(provider, createModelItem('claude-3-haiku-20240307'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('claude-3.5-sonnet-20241022'))).toBe(
      false,
    )
    expect(isAgentCompatibleModel(provider, createModelItem('gemini-2.5-flash-lite'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('Gemini 2.5 Flash'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('Gemini 2.0 Flash'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('gemini-2.5-pro-preview'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('Gemini 3.1 Flash-Lite Preview'))).toBe(
      false,
    )
    expect(isAgentCompatibleModel(provider, createModelItem('gemini-1.5-flash-8b'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('Nano Banana Pro'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('grok-code-fast'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('grok-code-fast-1'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('grok-4-beta'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('grok-2'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('grok-3-mini'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('deepseek-chat'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('deepseek-coder'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('deepseek-reasoner'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('deepseek-chat-v3'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('deepseek-R1'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('DeepSeek-R1-Distill-Qwen-32B'))).toBe(
      false,
    )
    expect(isAgentCompatibleModel(provider, createModelItem('deepseek-v3.1'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('abab6.5-chat'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('minimax-text-01'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('minimax-m1'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('minimax-m2'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('minimax-m2-chat'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('kimi-k2-thinking'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('moonshot-v1-128k'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('qvq-max'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('qwq-plus'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('qwen-max'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('qwen2.5-72b-instruct'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('qwen2.5-coder-32b-instruct'))).toBe(
      false,
    )
    expect(isAgentCompatibleModel(provider, createModelItem('qwen3-coder-plus'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('qwen3.5-max'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('qwen3.5-flash'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('qwen-flash'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('qwen-mt-flash'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('farui-plus'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('chatglm-3-turbo'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('glm-3-turbo'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('glm-4-airx'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('glm-4.7'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('glm-z1-flash'))).toBe(false)
    expect(isAgentCompatibleModel(provider, createModelItem('glm-z2-plus'))).toBe(false)
  })

  it('should ignore provider when evaluating blacklist patterns', () => {
    expect(isAgentCompatibleModel(createModel('custom-provider'), createModelItem('gpt-4o'))).toBe(
      false,
    )
    expect(
      isAgentCompatibleModel(
        createModel('custom-provider'),
        createModelItem('claude-3-haiku-20240307'),
      ),
    ).toBe(false)
    expect(isAgentCompatibleModel(createModel('openai'), createModelItem('claude-sonnet-4'))).toBe(
      true,
    )
  })

  it('should evaluate blacklist patterns against the English model label', () => {
    const provider = createModel('any-provider')

    expect(isAgentCompatibleModel(provider, createModelItemWithLabel('model-id', 'gpt-4o'))).toBe(
      false,
    )
    expect(
      isAgentCompatibleModel(provider, createModelItemWithLabel('gpt-4o', 'safe-model-label')),
    ).toBe(true)
  })

  it('should allow unconfigured models from providers with blacklisted model families', () => {
    const provider = createModel('any-provider')

    expect(isAgentCompatibleModel(provider, createModelItem('claude-sonnet-4'))).toBe(true)
    expect(isAgentCompatibleModel(provider, createModelItem('gemini-2.5-pro'))).toBe(true)
    expect(isAgentCompatibleModel(provider, createModelItem('Gemini 2.5 Pro'))).toBe(true)
    expect(isAgentCompatibleModel(provider, createModelItem('grok-4'))).toBe(true)
    expect(isAgentCompatibleModel(provider, createModelItem('qwen3.7-max'))).toBe(true)
  })

  it('should allow Qwen flash models from 3.6 onward', () => {
    const provider = createModel('any-provider')

    expect(isAgentCompatibleModel(provider, createModelItem('qwen3.6-flash'))).toBe(true)
    expect(isAgentCompatibleModel(provider, createModelItem('qwen3.7-flash'))).toBe(true)
    expect(isAgentCompatibleModel(provider, createModelItem('qwen3.7-flash-2026-07-15'))).toBe(true)
    expect(isAgentCompatibleModel(provider, createModelItem('qwen3.8-flash'))).toBe(true)
  })

  it('should use declared function-calling capability for customizable models', () => {
    const provider = createModel('openai-api-compatible')

    // Regression: customizable qwen-max must not be blocked by the predefined
    // family blacklist when tool-call is declared (#42092 / #39623).
    expect(
      isAgentCompatibleModel(
        provider,
        createModelItem('qwen-max', {
          fetch_from: ConfigurationMethodEnum.customizableModel,
          features: [ModelFeatureEnum.toolCall],
        }),
      ),
    ).toBe(true)
    expect(
      isAgentCompatibleModel(
        provider,
        createModelItemWithLabel('custom-id', 'gpt-4o', {
          fetch_from: ConfigurationMethodEnum.customizableModel,
          features: [ModelFeatureEnum.multiToolCall],
        }),
      ),
    ).toBe(true)
    expect(
      isAgentCompatibleModel(
        provider,
        createModelItem('custom-model', {
          fetch_from: ConfigurationMethodEnum.customizableModel,
          features: [ModelFeatureEnum.streamToolCall],
        }),
      ),
    ).toBe(true)
    expect(
      isAgentCompatibleModel(
        provider,
        createModelItem('custom-model', {
          fetch_from: ConfigurationMethodEnum.customizableModel,
          features: undefined,
        }),
      ),
    ).toBe(false)
    expect(
      isAgentCompatibleModel(
        provider,
        createModelItem('custom-model', {
          fetch_from: ConfigurationMethodEnum.customizableModel,
          features: [ModelFeatureEnum.vision],
        }),
      ),
    ).toBe(false)
  })

  it('should keep predefined-model blacklist behavior unchanged', () => {
    const provider = createModel('qwen')

    expect(isAgentCompatibleModel(provider, createModelItem('qwen-max'))).toBe(false)
    expect(
      isAgentCompatibleModel(
        provider,
        createModelItem('qwen-max', {
          fetch_from: ConfigurationMethodEnum.predefinedModel,
          features: [ModelFeatureEnum.toolCall],
        }),
      ),
    ).toBe(false)
  })
})

describe('isAgentSuggestedModel', () => {
  it('should not auto-suggest customizable models that match curated suggestion patterns', () => {
    const provider = createModel('openai-api-compatible')

    // Label matches agentSuggestedModelPatterns; must not become Suggested when customizable (#42092).
    expect(
      isAgentSuggestedModel(
        provider,
        createModelItem('qwen3.7-max', {
          fetch_from: ConfigurationMethodEnum.customizableModel,
          features: [ModelFeatureEnum.toolCall],
        }),
      ),
    ).toBe(false)
    expect(
      isAgentSuggestedModel(
        provider,
        createModelItem('qwen-max', {
          fetch_from: ConfigurationMethodEnum.customizableModel,
          features: [ModelFeatureEnum.toolCall],
        }),
      ),
    ).toBe(false)
  })
  it('should suggest configured Agent baseline models by English label', () => {
    const provider = createModel('any-provider')

    expect(isAgentSuggestedModel(provider, createModelItem('gpt-5.5'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('gpt-5.5-pro'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('gpt-5.6'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('gpt-5.6-sol'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('gpt-5.6-terra'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('gpt-5.6-luna'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('Claude Opus 4.8'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('opus-4.7'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('Claude Sonnet 4.6'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('Gemini 3.1 Pro Preview'))).toBe(false)
    expect(isAgentSuggestedModel(provider, createModelItem('Gemini 3.1 Pro Preview 001'))).toBe(
      false,
    )
    expect(isAgentSuggestedModel(provider, createModelItem('grok-4.3'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('deepseek-v4-pro'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('deepseek-v4-flash'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('kimi-k2.6'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('minimax-m3'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('qwen3.7-max'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('qwen3-coder-plus'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('glm-5.1'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('other-model'))).toBe(false)
  })

  it('should suggest the latest flagship models by their official plugin labels', () => {
    const provider = createModel('any-provider')

    expect(isAgentSuggestedModel(provider, createModelItem('claude-opus-4-8'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('claude-opus-4-7'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('claude-sonnet-4-6'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('claude-opus-5-5'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('claude-sonnet-5-5'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('claude-fable-5-1'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('gpt-6-astra'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('gpt-6-sol'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('gpt-6-luna'))).toBe(true)
    expect(
      isAgentSuggestedModel(
        provider,
        createModelItem('GPT-6 Luna (Question Classifier · Decisions)'),
      ),
    ).toBe(false)
    expect(isAgentSuggestedModel(provider, createModelItem('grok-4.6'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('qwen3.8-max'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('kimi-k3.1-pro'))).toBe(true)
    expect(isAgentSuggestedModel(provider, createModelItem('kimi-k3.1-pro-highspeed'))).toBe(false)
    expect(isAgentSuggestedModel(provider, createModelItem('glm-5.3'))).toBe(true)
  })

  it('should evaluate suggestions against the English model label', () => {
    const provider = createModel('any-provider')

    expect(
      isAgentSuggestedModel(provider, createModelItemWithLabel('model-id', 'GPT 5.5 Pro')),
    ).toBe(true)
    expect(
      isAgentSuggestedModel(provider, createModelItemWithLabel('gpt-5.5', 'safe-model-label')),
    ).toBe(false)
  })
})
