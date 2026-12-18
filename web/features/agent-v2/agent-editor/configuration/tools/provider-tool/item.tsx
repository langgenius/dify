'use client'

import type { CollapsibleProps } from '@langgenius/dify-ui/collapsible'
import type { ComponentProps } from 'react'
import type { ToolSettingTarget } from '../types'
import type {
  AgentProviderTool,
  AgentToolAction,
} from '@/features/agent-v2/agent-composer/form-state'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useQuery } from '@tanstack/react-query'
import { memo, useCallback, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import Authorized from '@/app/components/plugins/plugin-auth/authorized'
import AuthorizedInNode from '@/app/components/plugins/plugin-auth/authorized-in-node'
import { usePluginAuth } from '@/app/components/plugins/plugin-auth/hooks/use-plugin-auth'
import { AuthCategory } from '@/app/components/plugins/plugin-auth/types'
import { CollectionType } from '@/app/components/tools/types'
import BlockIcon from '@/app/components/workflow/block-icon'
import { InstallPluginButton } from '@/app/components/workflow/nodes/_base/components/install-plugin-button'
import { BlockEnum } from '@/app/components/workflow/types'
import { getMarketplacePluginIconUrl } from '@/features/marketplace/api'
import { marketplacePluginManifestQueryOptions } from '@/service/plugin-list-queries'
import { useAgentOrchestrateReadOnly } from '../../read-only-context'
import { ToolCallLimit } from './call-limit'

function ProviderIcon({
  icon,
  iconDark,
  providerType,
  iconClassName,
}: {
  icon?: AgentProviderTool['icon']
  iconDark?: AgentProviderTool['iconDark']
  providerType: AgentProviderTool['providerType']
  iconClassName: string
}) {
  if (icon || iconDark) {
    return (
      <BlockIcon
        className="shrink-0"
        type={BlockEnum.Tool}
        toolIcon={icon}
        toolIconDark={iconDark}
        toolProviderType={providerType}
      />
    )
  }

  return (
    <span className="flex size-5 shrink-0 items-center justify-center rounded-md border-[0.5px] border-effects-icon-border bg-background-default-dodge">
      <span aria-hidden className={cn('size-3.5', iconClassName)} />
    </span>
  )
}

function UnauthorizedCredentialStatus({
  tool,
  onCredentialChange,
}: {
  tool: AgentProviderTool
  onCredentialChange: (
    credentialId?: string,
    credentialType?: AgentProviderTool['credentialType'],
  ) => void
}) {
  const { t } = useTranslation(['tools'])
  const [isOpen, setIsOpen] = useState(false)
  const pluginPayload = useMemo(
    () => ({
      provider: tool.id,
      category: AuthCategory.tool,
      providerType: tool.providerType,
    }),
    [tool.id, tool.providerType],
  )
  const {
    canApiKey,
    canOAuth,
    credentials,
    invalidPluginCredentialInfo,
    notAllowCustomCredential,
  } = usePluginAuth(pluginPayload, true)
  const handleCredentialUpdate = useCallback(() => {
    invalidPluginCredentialInfo()
    onCredentialChange(undefined, tool.credentialType)
  }, [invalidPluginCredentialInfo, onCredentialChange, tool.credentialType])
  const handleAuthorizationItemClick = useCallback(
    (id: string) => {
      const credential = credentials.find((item) => item.id === id)
      onCredentialChange(id, credential?.credential_type ?? tool.credentialType)
      setIsOpen(false)
    },
    [credentials, onCredentialChange, tool.credentialType],
  )
  const renderTrigger = useCallback(
    (open: boolean, triggerProps: ComponentProps<'button'>) => (
      <Button
        {...triggerProps}
        variant="secondary"
        size="sm"
        className={cn('shrink-0', open && 'bg-components-button-secondary-bg-hover')}
      >
        {t(($) => $.notAuthorized, { ns: 'tools' })}
        <StatusDot status="warning" />
      </Button>
    ),
    [t],
  )

  return (
    <Authorized
      pluginPayload={pluginPayload}
      credentials={credentials}
      canOAuth={canOAuth}
      canApiKey={canApiKey}
      renderTrigger={renderTrigger}
      isOpen={isOpen}
      onOpenChange={setIsOpen}
      sideOffset={4}
      align="end"
      triggerPopupSameWidth={false}
      popupClassName="w-[360px]"
      disableSetDefault
      onItemClick={handleAuthorizationItemClick}
      showItemSelectedIcon
      onUpdate={handleCredentialUpdate}
      notAllowCustomCredential={notAllowCustomCredential}
    />
  )
}

function UninstalledPluginStatus({
  installInfo,
  extraIdentifiers,
  onInstall,
}: {
  installInfo?: string
  extraIdentifiers: string[]
  onInstall: () => void
}) {
  const { t } = useTranslation(['plugin'])

  if (installInfo) {
    return (
      <InstallPluginButton
        size="sm"
        uniqueIdentifier={installInfo}
        extraIdentifiers={extraIdentifiers}
        onSuccess={onInstall}
      />
    )
  }

  return (
    <span className="flex h-6 shrink-0 items-center rounded-md border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg px-2 system-xs-medium text-components-button-secondary-text shadow-xs backdrop-blur-[5px]">
      {t(($) => $['detailPanel.toolSelector.uninstalledTitle'], { ns: 'plugin' })}
      <StatusDot className="ms-2" status="warning" />
    </span>
  )
}

function CredentialStatus({
  tool,
  onCredentialChange,
}: {
  tool: AgentProviderTool
  onCredentialChange: (
    credentialId?: string,
    credentialType?: AgentProviderTool['credentialType'],
  ) => void
}) {
  const canSwitchCredential = tool.providerType === CollectionType.builtIn && tool.allowDelete
  const handleAuthorizationItemClick = useCallback(
    (id: string) => {
      onCredentialChange(
        id === '__workspace_default__' ? undefined : id || undefined,
        tool.credentialType,
      )
    },
    [onCredentialChange, tool.credentialType],
  )
  const handleDefaultCredentialChange = useCallback(
    (id?: string) => {
      if (!tool.credentialId && id) onCredentialChange(id, tool.credentialType)
    },
    [onCredentialChange, tool.credentialId, tool.credentialType],
  )

  if (tool.credentialVariant === 'none') return null

  if (tool.credentialVariant === 'unauthorized') {
    return <UnauthorizedCredentialStatus tool={tool} onCredentialChange={onCredentialChange} />
  }

  if (!canSwitchCredential) return null

  return (
    <div className="shrink-0">
      <AuthorizedInNode
        pluginPayload={{
          provider: tool.id,
          category: AuthCategory.tool,
          providerType: tool.providerType,
        }}
        credentialId={tool.credentialId}
        onAuthorizationItemClick={handleAuthorizationItemClick}
        onDefaultCredentialChange={handleDefaultCredentialChange}
      />
    </div>
  )
}

const ProviderToolActionItem = memo(
  ({
    action,
    tool,
    onConfigureAction,
    onRemoveAction,
  }: {
    action: AgentToolAction
    tool: AgentProviderTool
    onConfigureAction: (target: ToolSettingTarget) => void
    onRemoveAction: (actionId: string) => void
  }) => {
    const { t } = useTranslation(['agentV2'])
    const { t: tCommon } = useTranslation(['common'])
    const readOnly = useAgentOrchestrateReadOnly()
    const handleConfigureAction = useCallback(() => {
      onConfigureAction({ actionId: action.id, toolId: tool.id })
    }, [action.id, onConfigureAction, tool.id])
    const handleRemoveAction = useCallback(() => {
      onRemoveAction(action.id)
    }, [action.id, onRemoveAction])

    return (
      <div className="group relative flex min-h-6.5 items-center gap-1 rounded-md py-px ps-1 pe-0 hover:bg-state-base-hover">
        <div className="absolute inset-s-[13.5px] top-0 bottom-0 w-px bg-divider-regular" />
        <div className="flex h-6 min-w-0 flex-1 items-center gap-1 ps-7">
          <span className="min-w-0 truncate system-sm-regular text-text-secondary">
            {action.name}
          </span>
          <ToolCallLimit action={action} toolId={tool.id} readOnly={readOnly} />
        </div>
        {!readOnly && (
          <div className="hidden shrink-0 items-center gap-1 px-0.5 group-focus-within:flex group-hover:flex">
            <Tooltip>
              <TooltipTrigger
                render={
                  <IconButton
                    aria-label={t(($) => $['agentDetail.configure.tools.editAction'], {
                      name: action.name,
                    })}
                    onClick={handleConfigureAction}
                  >
                    <span aria-hidden className="i-ri-equalizer-2-line size-4" />
                  </IconButton>
                }
              />
              <TooltipContent>{tCommon(($) => $['operation.edit'])}</TooltipContent>
            </Tooltip>
            <Tooltip>
              <TooltipTrigger
                render={
                  <IconButton
                    aria-label={t(($) => $['agentDetail.configure.tools.removeAction'], {
                      name: action.name,
                    })}
                    tone="destructive"
                    onClick={handleRemoveAction}
                  >
                    <span aria-hidden className="i-ri-delete-bin-line size-4" />
                  </IconButton>
                }
              />
              <TooltipContent>{tCommon(($) => $['operation.remove'])}</TooltipContent>
            </Tooltip>
          </div>
        )}
      </div>
    )
  },
)

export const AgentProviderToolItem = memo(
  ({
    tool,
    isInstalled,
    isExpanded,
    onOpenChange,
    onConfigureAction,
    onRemoveAction,
    onRemoveProvider,
    onCredentialChange,
    onInstall,
  }: {
    tool: AgentProviderTool
    isInstalled?: boolean
    isExpanded: boolean
    onOpenChange: NonNullable<CollapsibleProps['onOpenChange']>
    onConfigureAction: (target: ToolSettingTarget) => void
    onRemoveAction: (actionId: string) => void
    onRemoveProvider: () => void
    onInstall: () => void
    onCredentialChange: (
      credentialId?: string,
      credentialType?: AgentProviderTool['credentialType'],
    ) => void
  }) => {
    const { t } = useTranslation(['agentV2'])
    const { t: tCommon } = useTranslation(['common'])
    const readOnly = useAgentOrchestrateReadOnly()
    const [removeDialogOpen, setRemoveDialogOpen] = useState(false)
    const removeConfirmedRef = useRef(false)
    const shouldFetchPluginManifest =
      isInstalled === false && !!tool.pluginId && !tool.pluginUniqueIdentifier
    const { data: pluginManifestData } = useQuery(
      marketplacePluginManifestQueryOptions(shouldFetchPluginManifest ? tool.pluginId! : ''),
    )
    const pluginManifest = pluginManifestData?.data.plugin
    const icon =
      tool.icon ??
      (pluginManifest && tool.pluginId ? getMarketplacePluginIconUrl(tool.pluginId) : undefined)
    const installInfo = tool.pluginUniqueIdentifier ?? pluginManifest?.latest_package_identifier
    const installIdentifiers = [tool.pluginId, tool.id].filter((identifier): identifier is string =>
      Boolean(identifier),
    )
    const displayName = tool.displayName ?? tool.name

    return (
      <Collapsible
        open={isExpanded}
        onOpenChange={onOpenChange}
        className="overflow-hidden rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg p-1 shadow-xs shadow-shadow-shadow-3"
      >
        <div className="flex min-h-7 items-center gap-1 rounded-lg py-0.5 ps-1 pe-0.5">
          <CollapsibleTrigger className="group/collapsible flex min-h-0 w-full min-w-0 flex-1 touch-manipulation items-center justify-start gap-2 rounded-md pe-1 text-start system-sm-medium text-text-secondary select-none">
            <ProviderIcon
              providerType={tool.providerType}
              icon={icon}
              iconDark={tool.iconDark}
              iconClassName={tool.iconClassName}
            />
            <span className="flex min-w-0 items-center">
              <span
                title={displayName}
                className="min-w-0 truncate system-sm-medium text-text-primary"
              >
                {displayName}
              </span>
              <span
                aria-hidden
                className={cn(
                  'i-custom-vender-solid-arrows-arrow-down-round-fill size-4 shrink-0 -rotate-90 text-text-quaternary transition-transform group-data-panel-open/collapsible:rotate-0 motion-reduce:transition-none',
                )}
              />
            </span>
          </CollapsibleTrigger>
          {!readOnly && (
            <AlertDialog
              open={removeDialogOpen}
              onOpenChange={setRemoveDialogOpen}
              onOpenChangeComplete={(open) => {
                if (!open && removeConfirmedRef.current) {
                  removeConfirmedRef.current = false
                  onRemoveProvider()
                }
              }}
            >
              <AlertDialogTrigger
                render={
                  <IconButton
                    aria-label={t(($) => $['agentDetail.configure.tools.removeProvider'])}
                    tone="destructive"
                  >
                    <span aria-hidden className="i-ri-delete-bin-line size-4" />
                  </IconButton>
                }
              />
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>
                    {t(($) => $['agentDetail.configure.tools.removeProvider'])}
                  </AlertDialogTitle>
                  <AlertDialogDescription>{displayName}</AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancelButton>
                    {tCommon(($) => $['operation.cancel'])}
                  </AlertDialogCancelButton>
                  <AlertDialogConfirmButton
                    onClick={() => {
                      removeConfirmedRef.current = true
                      setRemoveDialogOpen(false)
                    }}
                  >
                    {tCommon(($) => $['operation.remove'])}
                  </AlertDialogConfirmButton>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          )}
          {isInstalled === false && (
            <div className="shrink-0">
              <UninstalledPluginStatus
                installInfo={installInfo}
                extraIdentifiers={installIdentifiers}
                onInstall={onInstall}
              />
            </div>
          )}
          {!readOnly && isInstalled === true && (
            <CredentialStatus tool={tool} onCredentialChange={onCredentialChange} />
          )}
        </div>

        <CollapsiblePanel keepMounted>
          <div className="flex flex-col">
            {tool.actions.map((action) => (
              <ProviderToolActionItem
                key={action.id}
                action={action}
                tool={tool}
                onConfigureAction={onConfigureAction}
                onRemoveAction={onRemoveAction}
              />
            ))}
          </div>
        </CollapsiblePanel>
      </Collapsible>
    )
  },
)
