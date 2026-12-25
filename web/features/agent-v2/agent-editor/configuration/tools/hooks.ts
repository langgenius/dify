import type { ToolSettingTarget } from './types'
import type { ToolValue } from '@/app/components/workflow/block-selector/types'
import type { AgentCliTool, AgentTool } from '@/features/agent-v2/agent-composer/form-state'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { useAtomValue, useSetAtom } from 'jotai'
import { useMemo, useState } from 'react'
import {
  agentComposerToolsAtom,
  removeCliToolAtom,
  removeProviderToolActionAtom,
  removeProviderToolAtom,
  saveCliToolAtom,
} from '@/features/agent-v2/agent-composer/store-modules/tools'

const toSelectedToolValue = (tool: AgentTool): ToolValue[] => {
  if (tool.kind !== 'provider') return []

  return tool.actions.map((action) => ({
    provider_name: tool.id,
    tool_name: action.toolName,
    tool_label: action.name,
    tool_description: action.description,
  }))
}

export function useSelectedProviderTools() {
  const tools = useAtomValue(agentComposerToolsAtom)

  return useMemo(() => tools.flatMap(toSelectedToolValue), [tools])
}

export function useProviderToolSettingsSurface() {
  const removeProviderTool = useSetAtom(removeProviderToolAtom)
  const removeProviderToolAction = useSetAtom(removeProviderToolActionAtom)
  const [settingTarget, setSettingTarget] = useState<ToolSettingTarget | null>(null)

  const closeSettingTargetIfRemoved = (toolId: string, actionId?: string) => {
    setSettingTarget((target) => {
      if (!target || target.toolId !== toolId) return target
      if (actionId && target.actionId !== actionId) return target

      return null
    })
  }

  const deleteProviderTool = (toolId: string) => {
    closeSettingTargetIfRemoved(toolId)
    removeProviderTool(toolId)
  }

  const deleteProviderToolAction = (toolId: string, actionId: string) => {
    closeSettingTargetIfRemoved(toolId, actionId)
    removeProviderToolAction({ toolId, actionId })
  }

  const closeProviderSettingsDialog = () => {
    setSettingTarget(null)
  }

  return {
    settingTarget,
    setSettingTarget,
    deleteProviderTool,
    deleteProviderToolAction,
    closeProviderSettingsDialog,
  }
}

export function useCliToolDialogSurface() {
  const saveCliTool = useSetAtom(saveCliToolAtom)
  const removeCliTool = useSetAtom(removeCliToolAtom)
  const [cliToolDialog] = useState(() => createDialogHandle<AgentCliTool | null>())

  const openCliToolDialog = () => {
    cliToolDialog.openWithPayload(null)
  }

  const editCliTool = (tool: AgentCliTool) => {
    cliToolDialog.openWithPayload(tool)
  }

  const handleCliDialogSave = (tool: AgentCliTool) => {
    saveCliTool(tool)
    cliToolDialog.close()
  }

  return {
    cliToolDialog,
    deleteCliTool: removeCliTool,
    openCliToolDialog,
    editCliTool,
    handleCliDialogSave,
  }
}
