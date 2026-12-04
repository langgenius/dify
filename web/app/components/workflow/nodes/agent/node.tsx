import type { FC } from 'react'
import type { NodeProps } from '../../types'
import type { ToolIconProps } from './components/tool-icon'
import type { AgentNodeType } from './types'
import { memo, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { FormTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import { Group, GroupLabel } from '../_base/components/group'
import { SettingItem } from '../_base/components/setting-item'
import { ModelBar } from './components/model-bar'
import { ToolIcon } from './components/tool-icon'
import useConfig from './use-config'

const AgentNode: FC<NodeProps<AgentNodeType>> = (props) => {
  const { inputs, currentStrategy, currentStrategyStatus, pluginDetail } = useConfig(
    props.id,
    props.data,
  )
  const renderI18nObject = useRenderI18nObject()
  const { t } = useTranslation(['workflowAgent'])
  const models = useMemo(() => {
    if (!inputs) return []
    // if selected, show in node
    // if required and not selected, show empty selector
    // if not required and not selected, show nothing
    const models =
      currentStrategy?.parameters
        ?.filter((param) => param.type === FormTypeEnum.modelSelector)
        .reduce(
          (acc, param) => {
            const item = inputs.agent_parameters?.[param.name]?.value
            if (!item) {
              if (param.required) {
                acc.push({ param: param.name })
                return acc
              } else {
                return acc
              }
            }
            acc.push({ provider: item.provider, model: item.model, param: param.name })
            return acc
          },
          [] as Array<{ param: string } | { provider: string; model: string; param: string }>,
        ) || []
    return models
  }, [currentStrategy, inputs])

  const tools = useMemo(() => {
    const tools: Array<ToolIconProps> = []
    currentStrategy?.parameters?.forEach((param) => {
      if (param.type === FormTypeEnum.multiToolSelector) {
        const field = param.name
        const value = inputs.agent_parameters?.[field]?.value
        if (Array.isArray(value)) {
          value.forEach((item, idx) => {
            const providerName =
              item?.provider_show_name ||
              item?.provider_name ||
              item?.provider_id ||
              item?.plugin_id
            if (!providerName) return
            const providerType = item.type ?? item.provider_type
            tools.push({
              id: `${param.name}-${idx}`,
              providerName,
              providerId:
                item.provider_id ??
                (providerType || item.provider_show_name ? item.provider_name : undefined),
              providerType,
              pluginId: item.plugin_id,
            })
          })
        }
      }
    })
    return tools
  }, [currentStrategy?.parameters, inputs.agent_parameters])
  return (
    <div className="mb-1 space-y-1 px-3">
      {inputs.agent_strategy_name ? (
        <SettingItem
          label={t(($) => $['nodes.agent.strategy.shortLabel'], { ns: 'workflowAgent' })}
          status={
            currentStrategyStatus && !currentStrategyStatus.isExistInPlugin ? 'error' : undefined
          }
          tooltip={
            currentStrategyStatus && !currentStrategyStatus.isExistInPlugin
              ? t(($) => $['nodes.agent.strategyNotInstallTooltip'], {
                  ns: 'workflowAgent',
                  plugin: pluginDetail?.declaration.label
                    ? renderI18nObject(pluginDetail?.declaration.label)
                    : undefined,
                  strategy: inputs.agent_strategy_label ?? inputs.agent_strategy_name,
                })
              : undefined
          }
        >
          {inputs.agent_strategy_label}
        </SettingItem>
      ) : (
        <SettingItem label={t(($) => $['nodes.agent.strategyNotSet'], { ns: 'workflowAgent' })} />
      )}
      {models.length > 0 && (
        <Group
          label={
            <GroupLabel className="mt-1">
              {t(($) => $['nodes.agent.model'], { ns: 'workflowAgent' })}
            </GroupLabel>
          }
        >
          {models.map((model) => {
            return <ModelBar key={model.param} {...model} />
          })}
        </Group>
      )}
      {tools.length > 0 && (
        <Group
          label={
            <GroupLabel className="mt-1">
              {t(($) => $['nodes.agent.toolbox'], { ns: 'workflowAgent' })}
            </GroupLabel>
          }
        >
          <div className="grid grid-cols-10 gap-0.5">
            {tools.map((tool) => (
              <ToolIcon key={tool.id} {...tool} />
            ))}
          </div>
        </Group>
      )}
    </div>
  )
}

AgentNode.displayName = 'AgentNode'

export default memo(AgentNode)
