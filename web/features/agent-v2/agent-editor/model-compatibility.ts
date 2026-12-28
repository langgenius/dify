import type {
  ModelSelectorModel,
  ModelSelectorProvider,
} from '@/app/components/header/account-setting/model-provider-page/model-selector/types'
import { ConfigurationMethodEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { supportFunctionCall } from '@/utils/tool-call'

/** Local to Agent V2: runtime entities carry web `ConfigurationMethodEnum`, not API `FetchFrom`. */
type AgentCompatibilityModel = ModelSelectorModel & {
  fetch_from?: ConfigurationMethodEnum
}

const agentIncompatibleModelPatterns: RegExp[] = [
  // openai
  /^chatgpt-/i,
  /^gpt-5(?:$|-|\.1$|\.2$)/i,
  /^gpt.*(?:min|chat)/i,
  /^gpt.*nano/i,
  /^gpt-4/i,
  /^gpt-3/i,
  /^o[134](?:-|$)/i,

  // anthropic
  /^claude-3/i,

  // gemini
  /^gemini.*flash[ .-]lite/i,
  /^gemini[ .-]2(?![ .-]5[ .-]pro$)/i,
  /^gemini[ .-]1[ .-]5[ .-]flash(?:[ .-]8b)?(?:[ .-]|$)/i,
  /^Nano/i,

  // x
  /^grok-code-/i,
  /^grok.*beta/i,
  /^grok-(?:2|3)/i,

  // deepseek
  /^deepseek-(?:chat|coder|reasoner)(?:-|$)/i,
  /^deepseek-r1$/i,
  /^deepseek-r1-distill-/i,
  /^deepseek-v3/i,

  // qwen
  /^qvq-/i,
  /^qwq-/i,
  /^qwen-/i,
  /^qwen2/i,
  /^qwen3-/i,
  /^qwen3\.5/i,
  /^farui-plus$/i,

  // zhipu ai
  /^chatglm-(?:2|3)/i,
  /^glm-3/i,
  /^glm-4/i,
  /^glm-z/i,

  // moonshot
  /^kimi-k2-/i,
  /^moonshot-v1/i,

  // minimax
  /^abab/i,
  /^minimax-text-01$/i,
  /^minimax-m1$/i,
  /^minimax-m2(?:-|$)/i,
]

const agentSuggestedModelPatterns: RegExp[] = [
  // openai
  /^gpt[ .-]5\.5$/i,
  /^gpt[ .-]5\.5[ .-]pro$/i,
  /^gpt[ .-]5\.6(?:[ .-](?:sol|terra|luna))?$/i,
  /^gpt[ .-]6[ .-](?:astra|sol|luna)$/i,

  // anthropic
  /^(?:claude[ .-])?opus[ .-]4[ .-]8$/i,
  /^(?:claude[ .-])?opus[ .-]4[ .-]7$/i,
  /^(?:claude[ .-])?sonnet[ .-]4[ .-]6$/i,
  /^(?:claude[ .-])?opus[ .-]5[ .-]5$/i,
  /^(?:claude[ .-])?sonnet[ .-]5[ .-]5$/i,
  /^(?:claude[ .-])?fable[ .-]5[ .-]1$/i,

  // The Gemini model plugin quality is not strong enough yet, so do not recommend it for now.
  // /^gemini 3\.1 pro preview$/i,

  // x
  /^grok[ .-]4\.3$/i,
  /^grok[ .-]4\.6$/i,

  // deepseek
  /^deepseek[ .-]v4[ .-]pro$/i,
  /^deepseek[ .-]v4[ .-]flash$/i,

  // qwen
  /^qwen[ .-]?3\.7[ .-]max$/i,
  /^qwen[ .-]?3\.8[ .-]max$/i,
  /^qwen[ .-]?3[ .-]coder[ .-]plus$/i,

  // moonshot
  /^kimi[ .-]k2\.6$/i,
  /^kimi[ .-]k3\.1[ .-]pro$/i,

  // minimax
  /^minimax[ .-]m3$/i,

  // zhipuai
  /^glm[ .-]5\.1$/i,
  /^glm[ .-]5\.3$/i,
]

function isPredefinedModelBlacklisted(modelItem: ModelSelectorModel) {
  return agentIncompatibleModelPatterns.some((pattern) => pattern.test(modelItem.label.en_US))
}

export function isAgentCompatibleModel(
  _provider: ModelSelectorProvider,
  modelItem: AgentCompatibilityModel,
) {
  if (modelItem.fetch_from === ConfigurationMethodEnum.customizableModel)
    return supportFunctionCall(modelItem.features)

  return !isPredefinedModelBlacklisted(modelItem)
}

export function isAgentSuggestedModel(
  _provider: ModelSelectorProvider,
  modelItem: AgentCompatibilityModel,
) {
  if (modelItem.fetch_from === ConfigurationMethodEnum.customizableModel) return false

  return agentSuggestedModelPatterns.some((pattern) => pattern.test(modelItem.label.en_US))
}
