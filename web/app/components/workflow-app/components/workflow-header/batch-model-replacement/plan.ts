import type { ModelParameterRule } from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { LLMNodeType } from '@/app/components/workflow/nodes/llm/types'
import type { ParameterExtractorNodeType } from '@/app/components/workflow/nodes/parameter-extractor/types'
import type { QuestionClassifierNodeType } from '@/app/components/workflow/nodes/question-classifier/types'
import type { ModelConfig, Node } from '@/app/components/workflow/types'
import { ModelFeatureEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { ReasoningModeType } from '@/app/components/workflow/nodes/parameter-extractor/types'
import { BlockEnum } from '@/app/components/workflow/types'
import { mergeValidCompletionParams } from '@/utils/completion-params'
import { supportFunctionCall } from '@/utils/tool-call'

type ModelNodeData = LLMNodeType | ParameterExtractorNodeType | QuestionClassifierNodeType
export type ModelIdentity = Pick<ModelConfig, 'provider' | 'name'>
export type ReplacementModel = ModelIdentity & {
  mode: 'chat' | 'completion'
  features?: readonly string[] | null
}
type SkipReason = 'sameModel' | 'modelMode' | 'vision' | 'structuredOutput' | 'functionCalling'

const getStaticModelData = (node: Node): ModelNodeData | undefined => {
  const { data } = node
  switch (data.type) {
    case BlockEnum.LLM: {
      const llm = data as LLMNodeType
      // An empty selector also denotes an environment variable that has not been chosen.
      if (llm.model_selector) return
      return llm.model && llm
    }
    case BlockEnum.QuestionClassifier:
    case BlockEnum.ParameterExtractor: {
      const modelNode = data as QuestionClassifierNodeType | ParameterExtractorNodeType
      return modelNode.model && modelNode
    }
    default:
      return undefined
  }
}

export const getBatchModelCandidates = (nodes: readonly Node[]) =>
  nodes.flatMap((node) => {
    const data = getStaticModelData(node)
    return data ? [{ id: node.id, title: data.title, type: data.type, model: data.model }] : []
  })

const getSkipReason = (data: ModelNodeData, target: ReplacementModel): SkipReason | undefined => {
  if (data.model.provider === target.provider && data.model.name === target.name) return 'sameModel'
  // Chat messages and completion prompts have different shapes. Keep authored prompts intact.
  if (data.model.mode && data.model.mode !== target.mode) return 'modelMode'
  if (data.type === BlockEnum.LLM) {
    const { prompt_template, structured_output_enabled } = data as LLMNodeType
    if (prompt_template && Array.isArray(prompt_template) !== (target.mode === 'chat'))
      return 'modelMode'
    if (structured_output_enabled && !target.features?.includes(ModelFeatureEnum.StructuredOutput))
      return 'structuredOutput'
  }
  if (data.vision?.enabled && !target.features?.includes(ModelFeatureEnum.vision)) return 'vision'
  if (
    data.type === BlockEnum.ParameterExtractor &&
    (data as ParameterExtractorNodeType).reasoning_mode === ReasoningModeType.functionCall &&
    !supportFunctionCall(target.features)
  )
    return 'functionCalling'
}

export const planBatchModelReplacement = (
  nodes: readonly Node[],
  selectedIds: ReadonlySet<string>,
  target: ReplacementModel,
  rules: ModelParameterRule[],
) => {
  const replacements = new Map<string, { model: ModelConfig; removedParameters: string[] }>()
  const skipped = new Map<string, SkipReason>()

  for (const node of nodes) {
    if (!selectedIds.has(node.id)) continue
    const data = getStaticModelData(node)
    if (!data) continue
    const reason = getSkipReason(data, target)
    if (reason) {
      skipped.set(node.id, reason)
      continue
    }

    const { params, removedDetails } = mergeValidCompletionParams(
      data.model.completion_params,
      rules,
      true,
    )
    replacements.set(node.id, {
      model: {
        provider: target.provider,
        name: target.name,
        mode: target.mode,
        completion_params: params,
      },
      removedParameters: Object.keys(removedDetails),
    })
  }

  return { replacements, skipped }
}
