import { cn } from '@langgenius/dify-ui/cn'
import { BlockEnum } from './types'

const DEFAULT_ICON_CLASS_MAP: Record<BlockEnum, string | null> = {
  [BlockEnum.Start]: 'i-custom-vender-workflow-home',
  [BlockEnum.StartPlaceholder]: 'i-custom-vender-workflow-home',
  [BlockEnum.LLM]: 'i-custom-vender-workflow-llm',
  [BlockEnum.Code]: 'i-custom-vender-workflow-code',
  [BlockEnum.End]: 'i-custom-vender-workflow-end',
  [BlockEnum.IfElse]: 'i-custom-vender-workflow-if-else',
  [BlockEnum.HttpRequest]: 'i-custom-vender-workflow-http',
  [BlockEnum.Answer]: 'i-custom-vender-workflow-answer',
  [BlockEnum.KnowledgeRetrieval]: 'i-custom-vender-workflow-knowledge-retrieval',
  [BlockEnum.KnowledgeRetrievalV2]: 'i-custom-vender-workflow-knowledge-retrieval',
  [BlockEnum.QuestionClassifier]: 'i-custom-vender-workflow-question-classifier',
  [BlockEnum.TemplateTransform]: 'i-custom-vender-workflow-templating-transform',
  [BlockEnum.VariableAssigner]: 'i-custom-vender-workflow-variable-x',
  [BlockEnum.VariableAggregator]: 'i-custom-vender-workflow-variable-x',
  [BlockEnum.Assigner]: 'i-custom-vender-workflow-assigner',
  [BlockEnum.Tool]: 'i-custom-vender-workflow-variable-x',
  [BlockEnum.IterationStart]: 'i-custom-vender-workflow-variable-x',
  [BlockEnum.Iteration]: 'i-custom-vender-workflow-iteration',
  [BlockEnum.LoopStart]: 'i-custom-vender-workflow-variable-x',
  [BlockEnum.Loop]: 'i-custom-vender-workflow-loop',
  [BlockEnum.LoopEnd]: 'i-custom-vender-workflow-loop-end',
  [BlockEnum.AgentLoopStart]: 'i-custom-vender-workflow-variable-x',
  [BlockEnum.AgentLoop]: 'i-custom-vender-workflow-agent',
  [BlockEnum.AgentLoopEnd]: 'i-custom-vender-workflow-loop-end',
  [BlockEnum.IntentExecutor]: 'i-custom-vender-workflow-variable-x',
  [BlockEnum.ParameterExtractor]: 'i-custom-vender-workflow-parameter-extractor',
  [BlockEnum.DocExtractor]: 'i-custom-vender-workflow-docs-extractor',
  [BlockEnum.ListFilter]: 'i-custom-vender-workflow-list-filter',
  [BlockEnum.Agent]: 'i-custom-vender-workflow-agent',
  [BlockEnum.AgentV2]: 'i-custom-vender-workflow-agent',
  [BlockEnum.KnowledgeBase]: 'i-custom-vender-workflow-knowledge-base',
  [BlockEnum.DataSource]: 'i-custom-vender-workflow-datasource',
  [BlockEnum.DataSourceEmpty]: null,
  [BlockEnum.TriggerSchedule]: 'i-custom-vender-workflow-schedule',
  [BlockEnum.TriggerWebhook]: 'i-custom-vender-workflow-webhook-line',
  [BlockEnum.TriggerPlugin]: 'i-custom-vender-workflow-variable-x',
  [BlockEnum.HumanInput]: 'i-custom-vender-workflow-human-in-loop',
  [BlockEnum.HumanInputV2]: 'i-custom-vender-workflow-human-in-loop',
}

type BlockDefaultIconProps = {
  type: BlockEnum
  className?: string
}

export const BlockDefaultIcon = ({ type, className }: BlockDefaultIconProps) => {
  const iconClassName = DEFAULT_ICON_CLASS_MAP[type]
  if (!iconClassName) return null

  return <span aria-hidden className={cn(iconClassName, className)} />
}

export const VarBlockIcon = ({ type, className }: BlockDefaultIconProps) => {
  return <BlockDefaultIcon type={type} className={cn('size-3', className)} />
}
