'use client'

import type { ToolSettingTarget } from '../types'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import { Button } from '@langgenius/dify-ui/button'
import { Sheet, SheetClose, SheetContent, SheetTitle } from '@langgenius/dify-ui/sheet'
import { useAtomValue, useSetAtom } from 'jotai'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SettingBuiltInToolContent } from '@/app/components/app/configuration/config/agent/agent-tools/setting-built-in-tool'
import { useToolIssueMessage } from '@/app/components/tools/utils/agent-settings'
import {
  agentComposerToolsAtom,
  agentComposerToolSettingsAtom,
  saveProviderToolActionSettingsAtom,
} from '@/features/agent-v2/agent-composer/store-modules/tools'

export function ProviderToolSettingsDialog({
  settingTarget,
  collection,
  onClose,
  onRemove,
  catalogStatus,
}: {
  settingTarget: ToolSettingTarget | null
  collection?: ToolWithProvider
  onClose: () => void
  onRemove: (toolId: string, actionId: string) => void
  catalogStatus?: 'loading' | 'retry'
}) {
  const getMessage = useToolIssueMessage()
  const { t } = useTranslation(['common'])
  const tools = useAtomValue(agentComposerToolsAtom)
  const toolSettings = useAtomValue(agentComposerToolSettingsAtom)
  const setTools = useSetAtom(agentComposerToolsAtom)
  const saveProviderToolActionSettings = useSetAtom(saveProviderToolActionSettingsAtom)
  const currentTarget = useMemo(() => {
    if (!settingTarget) return null

    const tool = tools.find((tool) => tool.kind === 'provider' && tool.id === settingTarget.toolId)
    if (tool?.kind !== 'provider') return null

    const action = tool.actions.find((action) => action.id === settingTarget.actionId)
    if (!action) return null

    // Provider-wide selections retain their wildcard. A per-operation override takes precedence at runtime.
    const operation = action.providerWide
      ? (settingTarget.operation ??
        collection?.tools.find(
          (entry) => !tool.actions.some((other) => other.toolName === entry.name),
        )?.name)
      : action.toolName
    return { action, tool, collection, catalogStatus, operation }
  }, [settingTarget, tools, collection, catalogStatus])
  const handleSave = useCallback(
    (value: Record<string, unknown>) => {
      if (!currentTarget) return

      const { action, tool, operation } = currentTarget
      if (!operation) return
      const actionId = action.providerWide ? `${tool.id}:${operation}` : action.id
      if (action.providerWide) {
        setTools((current) =>
          current.map((provider) =>
            provider.kind === 'provider' && provider.id === tool.id
              ? {
                  ...provider,
                  actions: [
                    ...provider.actions,
                    { id: actionId, name: operation, toolName: operation, description: '' },
                  ],
                }
              : provider,
          ),
        )
      }
      saveProviderToolActionSettings({ actionId, value })
      onClose()
    },
    [currentTarget, onClose, saveProviderToolActionSettings, setTools],
  )

  const [retained, setRetained] = useState(currentTarget)
  if (currentTarget && currentTarget !== retained) setRetained(currentTarget)
  const available = retained?.collection?.tools?.some((item) => item.name === retained?.operation)

  return (
    <Sheet
      open={!!currentTarget}
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
      onOpenChangeComplete={(open) => {
        if (!open) setRetained(null)
      }}
    >
      <SheetContent className="w-105">
        {retained &&
          (available && retained.collection && retained.operation && !retained.catalogStatus ? (
            <SettingBuiltInToolContent
              key={retained.action.id}
              agentV2
              toolName={retained.operation}
              setting={retained.action.providerWide ? undefined : toolSettings[retained.action.id]}
              collection={retained.collection}
              credentialId={retained.tool.credentialId}
              onSave={handleSave}
            />
          ) : (
            <div className="space-y-3 p-4">
              <SheetTitle>{retained.action.name}</SheetTitle>
              <p className="text-text-destructive">
                {getMessage({ type: retained.catalogStatus ?? 'unavailable' })}
              </p>
              <SheetClose render={<Button />}>{t(($) => $['operation.close'])}</SheetClose>
              {!retained.catalogStatus && (
                <Button onClick={() => onRemove(retained.tool.id, retained.action.id)}>
                  {t(($) => $['operation.remove'])}
                </Button>
              )}
            </div>
          ))}
      </SheetContent>
    </Sheet>
  )
}
