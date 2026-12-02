import type { TestRunOptions, TriggerOption } from '../header/test-run-menu.types'
import type { CommonNodeType } from '../types'
import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import useNodes from '@/app/components/workflow/store/workflow/use-nodes'
import { allTriggerPluginsQueryOptions } from '@/service/trigger-queries'
import { matchesProviderReference } from '@/utils/provider-reference'
import BlockIcon from '../block-icon'
import { TriggerType } from '../header/test-run-menu.types'
import { useStore } from '../store/workflow'
import { BlockEnum } from '../types'
import { getWorkflowEntryNode } from '../utils/workflow-entry'

export const useDynamicTestRunOptions = (): TestRunOptions => {
  const { t } = useTranslation(['workflow'])
  const nodes = useNodes()
  const buildInTools = useStore((s) => s.buildInTools)
  const customTools = useStore((s) => s.customTools)
  const workflowTools = useStore((s) => s.workflowTools)
  const mcpTools = useStore((s) => s.mcpTools)
  const { data: triggerPlugins } = useQuery(allTriggerPluginsQueryOptions())

  return useMemo(() => {
    const allTriggers: TriggerOption[] = []
    let userInput: TriggerOption | undefined

    for (const node of nodes) {
      const nodeData = node.data as CommonNodeType

      if (!nodeData?.type) continue

      if (nodeData.type === BlockEnum.Start) {
        userInput = {
          id: node.id,
          type: TriggerType.UserInput,
          name: nodeData.title || t(($) => $['blocks.start'], { ns: 'workflow' }),
          icon: <BlockIcon type={BlockEnum.Start} size="md" />,
          nodeId: node.id,
          enabled: true,
        }
      } else if (nodeData.type === BlockEnum.TriggerSchedule) {
        allTriggers.push({
          id: node.id,
          type: TriggerType.Schedule,
          name: nodeData.title || t(($) => $['blocks.trigger-schedule'], { ns: 'workflow' }),
          icon: <BlockIcon type={BlockEnum.TriggerSchedule} size="md" />,
          nodeId: node.id,
          enabled: true,
        })
      } else if (nodeData.type === BlockEnum.TriggerWebhook) {
        allTriggers.push({
          id: node.id,
          type: TriggerType.Webhook,
          name: nodeData.title || t(($) => $['blocks.trigger-webhook'], { ns: 'workflow' }),
          icon: <BlockIcon type={BlockEnum.TriggerWebhook} size="md" />,
          nodeId: node.id,
          enabled: true,
        })
      } else if (nodeData.type === BlockEnum.TriggerPlugin) {
        const provider = nodeData.provider_id
          ? triggerPlugins?.find(
              (plugin) =>
                plugin.name === nodeData.provider_id ||
                matchesProviderReference(plugin, nodeData.provider_id),
            )
          : undefined

        const icon = (
          <BlockIcon
            type={BlockEnum.TriggerPlugin}
            size="md"
            toolIcon={provider?.icon}
            toolIconDark={provider?.icon_dark}
          />
        )

        allTriggers.push({
          id: node.id,
          type: TriggerType.Plugin,
          name:
            nodeData.title ||
            (nodeData as any).plugin_name ||
            t(($) => $['blocks.trigger-plugin'], { ns: 'workflow' }),
          icon,
          nodeId: node.id,
          enabled: true,
        })
      }
    }

    if (!userInput) {
      const startNode = getWorkflowEntryNode(nodes)
      if (startNode && startNode.data?.type === BlockEnum.Start) {
        userInput = {
          id: startNode.id,
          type: TriggerType.UserInput,
          name:
            (startNode.data as CommonNodeType)?.title ||
            t(($) => $['blocks.start'], { ns: 'workflow' }),
          icon: <BlockIcon type={BlockEnum.Start} size="md" />,
          nodeId: startNode.id,
          enabled: true,
        }
      }
    }

    const triggerNodeIds = allTriggers
      .map((trigger) => trigger.nodeId)
      .filter((nodeId): nodeId is string => Boolean(nodeId))

    const runAll: TriggerOption | undefined =
      triggerNodeIds.length > 1
        ? {
            id: 'run-all',
            type: TriggerType.All,
            name: t(($) => $['common.runAllTriggers'], { ns: 'workflow' }),
            icon: (
              <div className="flex h-6 w-6 items-center justify-center rounded-lg border-[0.5px] border-white/2 bg-util-colors-purple-purple-500 text-white shadow-md">
                <span aria-hidden className="i-custom-vender-workflow-trigger-all size-4.5" />
              </div>
            ),
            relatedNodeIds: triggerNodeIds,
            enabled: true,
          }
        : undefined

    return {
      userInput,
      triggers: allTriggers,
      runAll,
    }
  }, [nodes, buildInTools, customTools, workflowTools, mcpTools, triggerPlugins, t])
}
