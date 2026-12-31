import type { ToolIconSources } from './utils/tool-icon-sources'
import type { PluginCategoryEnum } from '@/app/components/plugins/types'
import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'
import { PluginIdentityArtwork } from '@/app/components/plugins/marketplace/plugin-identity-icon'
import { BlockEnum } from './types'
import { BlockDefaultIcon } from './var-block-icon'

type BlockIconSize = 'xs' | 'sm' | 'md'

export type BlockIconProps = ToolIconSources & {
  type: BlockEnum
  size?: BlockIconSize
  className?: string
  iconClassName?: string
  pluginCategory?: PluginCategoryEnum
}

type BlockIconViewProps = BlockIconProps & {
  normalizeToolIconUrl?: (toolIcon: string) => string
}

const ICON_CONTAINER_CLASSNAME_SIZE_MAP: Record<BlockIconSize, string> = {
  xs: 'w-4 h-4 rounded-[5px] shadow-xs',
  sm: 'w-5 h-5 rounded-md shadow-xs',
  md: 'w-6 h-6 rounded-lg shadow-md',
}

const ICON_CLASSNAME_SIZE_MAP: Record<BlockIconSize, string> = {
  xs: 'size-3',
  sm: 'size-3.5',
  md: 'size-4',
}

const ICON_CONTAINER_BG_COLOR_MAP: Record<string, string> = {
  [BlockEnum.Start]: 'bg-util-colors-blue-brand-blue-brand-500',
  [BlockEnum.StartPlaceholder]: 'bg-util-colors-blue-brand-blue-brand-500',
  [BlockEnum.LLM]: 'bg-util-colors-indigo-indigo-500',
  [BlockEnum.Code]: 'bg-util-colors-blue-blue-500',
  [BlockEnum.End]: 'bg-util-colors-warning-warning-500',
  [BlockEnum.IfElse]: 'bg-util-colors-cyan-cyan-500',
  [BlockEnum.Iteration]: 'bg-util-colors-cyan-cyan-500',
  [BlockEnum.Loop]: 'bg-util-colors-cyan-cyan-500',
  [BlockEnum.LoopEnd]: 'bg-util-colors-warning-warning-500',
  [BlockEnum.AgentLoop]: 'bg-util-colors-indigo-indigo-500',
  [BlockEnum.AgentLoopEnd]: 'bg-util-colors-warning-warning-500',
  [BlockEnum.IntentExecutor]: 'bg-util-colors-blue-blue-500',
  [BlockEnum.HttpRequest]: 'bg-util-colors-violet-violet-500',
  [BlockEnum.Answer]: 'bg-util-colors-warning-warning-500',
  [BlockEnum.KnowledgeRetrieval]: 'bg-util-colors-green-green-500',
  [BlockEnum.KnowledgeRetrievalV2]: 'bg-util-colors-violet-violet-500',
  [BlockEnum.QuestionClassifier]: 'bg-util-colors-green-green-500',
  [BlockEnum.TemplateTransform]: 'bg-util-colors-blue-blue-500',
  [BlockEnum.VariableAssigner]: 'bg-util-colors-blue-blue-500',
  [BlockEnum.VariableAggregator]: 'bg-util-colors-blue-blue-500',
  [BlockEnum.Tool]: 'bg-util-colors-blue-blue-500',
  [BlockEnum.Assigner]: 'bg-util-colors-blue-blue-500',
  [BlockEnum.ParameterExtractor]: 'bg-util-colors-blue-blue-500',
  [BlockEnum.DocExtractor]: 'bg-util-colors-green-green-500',
  [BlockEnum.ListFilter]: 'bg-util-colors-cyan-cyan-500',
  [BlockEnum.Agent]: 'bg-util-colors-indigo-indigo-500',
  [BlockEnum.AgentV2]: 'bg-util-colors-indigo-indigo-500',
  [BlockEnum.HumanInput]: 'bg-util-colors-cyan-cyan-500',
  [BlockEnum.HumanInputV2]: 'bg-util-colors-cyan-cyan-500',
  [BlockEnum.KnowledgeBase]: 'bg-util-colors-warning-warning-500',
  [BlockEnum.DataSource]: 'bg-components-icon-bg-midnight-solid',
  [BlockEnum.TriggerSchedule]: 'bg-util-colors-violet-violet-500',
  [BlockEnum.TriggerWebhook]: 'bg-util-colors-blue-blue-500',
  [BlockEnum.TriggerPlugin]: 'bg-util-colors-blue-blue-500',
}

const pluginCategories: Partial<Record<BlockEnum, PluginCategoryEnum>> = {
  [BlockEnum.Tool]: 'tool',
  [BlockEnum.DataSource]: 'datasource',
  [BlockEnum.TriggerPlugin]: 'trigger',
}

const artworkSizes = { xs: 16, sm: 20, md: 24 } as const

const BlockIconView = (props: BlockIconViewProps) => {
  const {
    type,
    size = 'sm',
    className,
    iconClassName,
    toolIcon,
    toolIconDark,
    normalizeToolIconUrl,
  } = props
  const isStart = type === BlockEnum.Start
  const isStartPlaceholder = type === BlockEnum.StartPlaceholder
  const pluginCategory =
    props.pluginCategory ??
    (type === BlockEnum.Tool && props.toolProviderType === 'mcp' ? 'mcp' : pluginCategories[type])
  const resolveToolIcon = (icon: ToolIconSources['toolIcon']) =>
    typeof icon === 'string' && normalizeToolIconUrl ? normalizeToolIconUrl(icon) : icon

  if (isStart) {
    return (
      <span
        className={cn(
          'flex items-center justify-center border-[0.5px] border-white/2 bg-util-colors-blue-brand-blue-brand-500 text-white',
          ICON_CONTAINER_CLASSNAME_SIZE_MAP[size],
          className,
        )}
      >
        <span
          aria-hidden
          className={cn(
            'i-custom-vender-workflow-user-input',
            ICON_CLASSNAME_SIZE_MAP[size],
            iconClassName,
          )}
        />
      </span>
    )
  }

  if (isStartPlaceholder) {
    return (
      <span
        className={cn(
          'flex items-center justify-center border border-dashed border-components-panel-border bg-state-base-hover text-text-tertiary shadow-none',
          ICON_CONTAINER_CLASSNAME_SIZE_MAP[size],
          className,
        )}
      >
        <span
          aria-hidden
          className={cn(
            'i-custom-vender-workflow-start-placeholder text-text-primary opacity-30',
            ICON_CLASSNAME_SIZE_MAP[size],
            iconClassName,
          )}
        />
      </span>
    )
  }

  return (
    <span
      className={cn(
        'flex items-center justify-center border-[0.5px] border-white/2 text-white',
        ICON_CONTAINER_CLASSNAME_SIZE_MAP[size],
        pluginCategory ? '@container-size shadow-none!' : ICON_CONTAINER_BG_COLOR_MAP[type],
        className,
      )}
    >
      {pluginCategory ? (
        <PluginIdentityArtwork
          size={artworkSizes[size]}
          emojiSize="min(16px, 100cqmin)"
          className="shrink-0 overflow-hidden rounded-md"
          src={resolveToolIcon(toolIcon)}
          darkSrc={resolveToolIcon(toolIconDark)}
          category={pluginCategory}
        />
      ) : (
        <BlockDefaultIcon
          type={type}
          className={cn(ICON_CLASSNAME_SIZE_MAP[size], iconClassName)}
        />
      )}
    </span>
  )
}

export default memo(BlockIconView)
