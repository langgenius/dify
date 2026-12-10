import type { ReactElement, ReactNode, RefObject } from 'react'
import type { AgentRosterNodeData } from '@/app/components/workflow/block-selector/types'
import type { ExternalAgentWorkflowPreviewAgent } from '@/features/agent-v2/external-agent/workflow-preview/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
import {
  Drawer,
  DrawerClose,
  DrawerContent,
  DrawerPopup,
  DrawerPortal,
  DrawerTitle,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Suspense, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { WorkflowAgentSelectorContent } from '@/app/components/workflow/block-selector/workflow-agent-selector'
import { getAgentACLCapabilities } from '@/features/agent-v2/acl'
import { useCanCreateAgents } from '@/features/agent-v2/permissions'
import { EditInConsoleLink } from './edit-in-console-link'
import { InlineAgentLoading } from './inline-agent-loading'

const i18nPrefix = 'nodes.agent'
type AgentRosterDrawerMode = 'setup' | 'detail'

type AgentRosterDisplayData = {
  description?: string | null
  icon?: string | null
  icon_background?: string | null
  icon_type?: string | null
  id: string
  name: string
  permission_keys?: string[]
  role?: string | null
}

function AgentRosterAvatar({
  agent,
  size = 'lg',
  className,
}: {
  agent: AgentRosterDisplayData
  size?: 'xs' | 'md' | 'lg'
  className?: string
}) {
  const iconSize = size === 'md' ? 'medium' : size === 'xs' ? 'tiny' : 'small'

  return <AppIcon size={iconSize} className={className} icon={{ ...agent, icon_url: agent.icon }} />
}

function InlineSetupAvatar({ className }: { className?: string }) {
  return (
    <span
      className={cn(
        'flex size-8 shrink-0 items-center justify-center rounded-full bg-background-default-burn',
        className,
      )}
    >
      <span
        aria-hidden
        className="i-custom-vender-agent-v2-configure h-3.5 w-3 text-text-tertiary"
      />
    </span>
  )
}

function AgentRosterDrawer({
  agent,
  children,
  isInlineSetup = false,
  mode = 'detail',
  open,
  portalContainerRef,
  showAccessIcon = true,
  showConsoleLink = true,
  showDetailActions = true,
  isCopyPending = false,
  onMakeCopy,
  onSaveInlineToRoster,
  onClose,
}: {
  agent: AgentRosterDisplayData
  children?: ReactNode
  isInlineSetup?: boolean
  isCopyPending?: boolean
  mode?: AgentRosterDrawerMode
  open: boolean
  portalContainerRef: RefObject<HTMLDivElement | null>
  showAccessIcon?: boolean
  showConsoleLink?: boolean
  showDetailActions?: boolean
  onMakeCopy?: () => void
  onSaveInlineToRoster?: () => void
  onClose: () => void
}) {
  const { t } = useTranslation(['workflow', 'common', 'workflowAgent', 'agentRoster'])
  const canCreateAgents = useCanCreateAgents()
  const isSetup = mode === 'setup'
  const title = isInlineSetup
    ? t(($) => $[`${i18nPrefix}.roster.inlineSetup.name`], { ns: 'workflowAgent' })
    : agent.name
  const description = isSetup
    ? t(($) => $[`${i18nPrefix}.roster.inlineSetup.description`], { ns: 'workflowAgent' })
    : agent.role
  const canConfigureAgent = getAgentACLCapabilities(agent.permission_keys).canConfigure
  const showInlineActions = isInlineSetup && !!onSaveInlineToRoster && canCreateAgents

  return (
    <Drawer
      open={open}
      modal={false}
      disablePointerDismissal
      swipeDirection="right"
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onClose()
      }}
    >
      <DrawerPortal container={portalContainerRef}>
        {/* Portaled into the panel, not body: keep a layer above the panel's positioned content. */}
        <DrawerViewport className="pointer-events-none z-50">
          <DrawerPopup
            className="pointer-events-auto p-0 data-[swipe-direction=right]:top-14 data-[swipe-direction=right]:bottom-1 data-[swipe-direction=right]:h-auto data-[swipe-direction=right]:rounded-2xl data-[swipe-direction=right]:shadow-2xl data-[swipe-direction=right]:shadow-shadow-shadow-5 data-[swipe-direction=right]:ring-divider-subtle"
            style={{
              right: 'var(--workflow-node-panel-right, 4px)',
              width: 'var(--workflow-node-panel-width, 400px)',
            }}
          >
            <DrawerContent className="h-full overflow-hidden">
              <header
                className={cn(
                  'flex shrink-0 flex-col border-b border-divider-subtle bg-components-panel-bg',
                  isSetup
                    ? 'h-16 px-4 py-3'
                    : showDetailActions
                      ? 'h-27 gap-3 py-3 ps-3 pe-4'
                      : 'py-3 ps-3 pe-4',
                )}
              >
                <div className="flex min-w-0 items-start justify-between">
                  <div
                    className={cn(
                      'flex min-w-0 flex-1',
                      isSetup
                        ? 'min-w-px items-center gap-2'
                        : 'h-10 items-center gap-2 px-0.5 py-0.5',
                    )}
                  >
                    {isInlineSetup ? (
                      <InlineSetupAvatar className="size-9" />
                    ) : (
                      <AgentRosterAvatar agent={agent} size="md" className="size-9" />
                    )}
                    <div
                      className={cn('flex min-w-0 flex-1 flex-col', isSetup ? '' : 'gap-0.5 py-px')}
                    >
                      <div className="flex min-w-0 items-center gap-1">
                        <DrawerTitle
                          className={cn(
                            'truncate',
                            isSetup
                              ? 'system-xl-semibold text-text-primary'
                              : 'system-sm-medium text-text-secondary',
                          )}
                        >
                          {title}
                        </DrawerTitle>
                        {!isSetup && showAccessIcon && (
                          <span
                            aria-hidden
                            className="i-ri-lock-line size-3 shrink-0 text-text-tertiary"
                          />
                        )}
                      </div>
                      {description && (
                        <p
                          className={cn(
                            isSetup ? 'min-w-full' : 'truncate',
                            'system-xs-regular text-text-tertiary',
                          )}
                        >
                          {description}
                        </p>
                      )}
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-1 py-1">
                    {showInlineActions && (
                      <>
                        <Menu modal={false}>
                          <MenuTrigger
                            render={
                              <IconButton
                                aria-label={t(($) => $[`${i18nPrefix}.roster.more`], {
                                  ns: 'workflowAgent',
                                })}
                                className="data-popup-open:bg-state-base-hover"
                              >
                                <span aria-hidden className="i-ri-more-fill size-4" />
                              </IconButton>
                            }
                          />
                          <MenuContent align="end" className="w-max min-w-44">
                            <MenuItem
                              className="gap-2 whitespace-nowrap"
                              onClick={onSaveInlineToRoster}
                            >
                              <span
                                aria-hidden
                                className="i-ri-inbox-archive-line size-4 shrink-0 text-text-tertiary"
                              />
                              <span>
                                {t(($) => $['roster.saveToRoster'], { ns: 'agentRoster' })}
                              </span>
                            </MenuItem>
                          </MenuContent>
                        </Menu>
                        <div className="flex h-3.5 items-start px-1">
                          <div className="h-full w-px bg-divider-regular" />
                        </div>
                      </>
                    )}
                    <DrawerClose
                      render={
                        <IconButton
                          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                          size="md"
                        >
                          <span aria-hidden="true" className="i-ri-close-line size-4" />
                        </IconButton>
                      }
                    />
                  </div>
                </div>
                {!isSetup && showDetailActions && (
                  <div className="flex h-8 gap-2 ps-1">
                    {showConsoleLink && canConfigureAgent && (
                      <EditInConsoleLink agentId={agent.id} />
                    )}
                    <Button
                      variant="secondary"
                      size="medium"
                      className="min-w-0 flex-1 px-3"
                      loading={isCopyPending}
                      onClick={onMakeCopy}
                    >
                      <span aria-hidden className="i-ri-file-copy-2-line size-4 shrink-0" />
                      <span className="truncate">
                        {t(($) => $[`${i18nPrefix}.roster.makeCopy`], { ns: 'workflowAgent' })}
                      </span>
                    </Button>
                  </div>
                )}
              </header>
              <div
                role="region"
                aria-label={t(($) => $[`${i18nPrefix}.roster.panelLabel`], {
                  ns: 'workflowAgent',
                  name: agent.name,
                })}
                className="min-h-0 flex-1 overflow-hidden bg-components-panel-bg"
              >
                <Suspense fallback={<InlineAgentLoading />}>
                  {children ?? <div className="h-full min-h-80 bg-components-panel-bg" />}
                </Suspense>
              </div>
            </DrawerContent>
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>
  )
}

function AgentRosterInlineConfigureDialog({
  agent,
  children,
  open,
  trigger,
  onOpenChange,
}: {
  agent: AgentRosterDisplayData
  children?: ReactNode
  open: boolean
  trigger: ReactElement
  onOpenChange: (open: boolean) => void
}) {
  const { t } = useTranslation(['workflow', 'workflowAgent', 'common'])

  return (
    <Dialog open={open} onOpenChange={onOpenChange} disablePointerDismissal>
      <DialogTrigger render={trigger} />
      <DialogContent className="h-190 w-280 overflow-hidden">
        <DialogTitle className="sr-only">{agent.name}</DialogTitle>
        <DialogDescription className="sr-only">
          {t(($) => $[`${i18nPrefix}.roster.inlineSetup.description`], { ns: 'workflowAgent' })}
        </DialogDescription>
        <div className="contents [--agent-preview-header-end:4.625rem] max-sm:[--agent-preview-header-end:3.5rem]">
          <Suspense fallback={<InlineAgentLoading />}>
            {children ?? <div className="h-full min-h-80 bg-components-panel-bg" />}
          </Suspense>
          <div className="absolute inset-e-5 top-3 flex items-center max-sm:inset-e-3">
            <span aria-hidden className="mx-3 h-3.5 w-px bg-divider-regular max-sm:hidden" />
            <DialogClose
              render={
                <IconButton size="lg" aria-label={t(($) => $['operation.close'], { ns: 'common' })}>
                  <span aria-hidden className="i-ri-close-line size-4" />
                </IconButton>
              }
            />
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}

type PanelTriggerProps = {
  name: string
  onClick?: () => void
  isLoading: boolean
  agentContent: ReactNode
  loadingContent: ReactNode
}

function RosterPanelTrigger({
  name,
  onClick,
  isLoading,
  agentContent,
  loadingContent,
}: PanelTriggerProps) {
  const { t } = useTranslation(['workflowAgent'])
  return (
    <button
      type="button"
      aria-label={t(($) => $[`${i18nPrefix}.roster.openPanel`], { ns: 'workflowAgent', name })}
      aria-busy={isLoading || undefined}
      className="flex h-13 w-full min-w-0 items-center gap-2 rounded-[10px] border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg py-2 ps-2 pe-4 text-start shadow-xs shadow-shadow-shadow-3 hover:bg-components-panel-on-panel-item-bg-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      onClick={onClick}
    >
      {isLoading ? loadingContent : agentContent}
      <span className="flex shrink-0 items-center text-text-tertiary">
        <span aria-hidden="true" className="i-ri-arrow-right-line size-4" />
      </span>
    </button>
  )
}

export function AgentRosterField({
  agent,
  agentId,
  canOpenPanel = true,
  errorMessage,
  isPanelOpen,
  isPanelCopyPending = false,
  isPending = false,
  isLoading = false,
  isInlineSetup = false,
  isRetrying = false,
  panelBody,
  panelMode = 'detail',
  showPanelDetailActions = true,
  portalContainerRef,
  onChange,
  onSelectExternal,
  onMakeCopy,
  onPanelOpenChange,
  onRetry,
  onSaveInlineToRoster,
  onStartFromScratch,
}: {
  agent?: AgentRosterDisplayData
  agentId?: string
  canOpenPanel?: boolean
  errorMessage?: string
  isPanelOpen?: boolean
  isPanelCopyPending?: boolean
  isLoading?: boolean
  isInlineSetup?: boolean
  isRetrying?: boolean
  isPending?: boolean
  panelBody?: ReactNode
  panelMode?: AgentRosterDrawerMode
  showPanelDetailActions?: boolean
  portalContainerRef: RefObject<HTMLDivElement | null>
  onChange: (agent: AgentRosterNodeData) => void
  onSelectExternal?: (agent: ExternalAgentWorkflowPreviewAgent) => void
  onMakeCopy?: () => void
  onPanelOpenChange?: (open: boolean) => void
  onRetry?: () => void
  onSaveInlineToRoster?: () => void
  onStartFromScratch?: () => void
}) {
  const { t } = useTranslation(['common', 'workflow', 'workflowAgent', 'agentRoster'])
  const labelId = useId()
  const [localPanelOpen, setLocalPanelOpen] = useState(false)
  const [pickerOpen, setPickerOpen] = useState(false)
  const panelOpen = isPanelOpen ?? localPanelOpen
  const setPanelOpen = onPanelOpenChange ?? setLocalPanelOpen
  const inlineSetupName = t(($) => $[`${i18nPrefix}.roster.inlineSetup.name`], {
    ns: 'workflowAgent',
  })
  const inlineSetupType = t(($) => $[`${i18nPrefix}.roster.inlineSetup.type`], {
    ns: 'workflowAgent',
  })
  const rosterRequiredMessage = t(($) => $['errorMsg.fieldRequired'], {
    ns: 'workflow',
    field: t(($) => $[`${i18nPrefix}.roster.label`], { ns: 'workflow' }),
  })
  const agentContent = agent ? (
    <>
      {isInlineSetup ? <InlineSetupAvatar /> : <AgentRosterAvatar agent={agent} />}
      <span className="flex min-w-0 flex-1 flex-col gap-0.5 py-px">
        <span className="truncate system-sm-medium text-text-secondary">
          {isInlineSetup ? inlineSetupName : agent.name}
        </span>
        <span className="truncate system-xs-regular text-text-tertiary">
          {isInlineSetup ? inlineSetupType : agent.role}
        </span>
      </span>
    </>
  ) : null
  const loadingContent = (
    <>
      <span aria-hidden className="size-8 shrink-0 rounded-lg bg-text-quaternary/20" />
      <span aria-hidden className="flex min-w-0 flex-1 flex-col gap-1.5">
        <span className="h-2.5 w-24 rounded-xs bg-text-quaternary/20" />
        <span className="h-2 w-16 rounded-xs bg-text-quaternary/15" />
      </span>
    </>
  )

  return (
    <div role="group" aria-labelledby={labelId} className="grid min-w-0 gap-1 px-4 py-2">
      <div className="flex h-6 items-center gap-2">
        <span
          id={labelId}
          className="min-w-0 flex-1 py-1 system-sm-semibold-uppercase text-text-secondary"
        >
          {t(($) => $['nodes.agent.roster.label'], { ns: 'workflow' })}
        </span>
        <Popover open={pickerOpen} onOpenChange={setPickerOpen}>
          <PopoverTrigger
            render={
              <Button
                variant="ghost"
                size="small"
                loading={isPending}
                className="shrink-0 text-text-tertiary data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
              />
            }
          >
            {t(($) => $[`${i18nPrefix}.roster.change`], { ns: 'workflowAgent' })}
          </PopoverTrigger>
          <PopoverContent align="start" className="w-92 max-w-[calc(100vw-2rem)] overflow-visible">
            <PopoverTitle className="sr-only">
              {t(($) => $['roster.nodeSelector.dialogLabel'], { ns: 'agentRoster' })}
            </PopoverTitle>
            <WorkflowAgentSelectorContent
              onSelect={onChange}
              onSelectExternal={onSelectExternal}
              onStartFromScratch={onStartFromScratch}
              onRequestClose={() => setPickerOpen(false)}
            />
          </PopoverContent>
        </Popover>
      </div>
      {errorMessage ? (
        <div
          role="alert"
          className="flex min-h-13 w-full min-w-0 items-center gap-2 rounded-[10px] border-[0.5px] border-state-destructive-border bg-components-panel-on-panel-item-bg py-2 ps-2 pe-2 text-start shadow-xs shadow-shadow-shadow-3"
        >
          <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-state-destructive-hover text-text-destructive">
            <span aria-hidden className="i-ri-error-warning-line size-4" />
          </span>
          <span className="line-clamp-2 min-w-0 flex-1 system-xs-medium text-text-destructive">
            {errorMessage}
          </span>
          {onRetry && (
            <Button
              variant="secondary"
              size="small"
              className="shrink-0"
              loading={isRetrying}
              onClick={onRetry}
            >
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          )}
        </div>
      ) : agent ? (
        canOpenPanel ? (
          <>
            {isInlineSetup ? (
              <AgentRosterInlineConfigureDialog
                agent={agent}
                open={panelOpen}
                trigger={
                  <RosterPanelTrigger
                    name={inlineSetupName}
                    isLoading={isLoading}
                    agentContent={agentContent}
                    loadingContent={loadingContent}
                  />
                }
                onOpenChange={setPanelOpen}
              >
                {panelBody}
              </AgentRosterInlineConfigureDialog>
            ) : (
              <>
                <RosterPanelTrigger
                  name={agent.name}
                  onClick={() => setPanelOpen(true)}
                  isLoading={isLoading}
                  agentContent={agentContent}
                  loadingContent={loadingContent}
                />
                <AgentRosterDrawer
                  agent={agent}
                  mode={panelMode}
                  open={panelOpen}
                  portalContainerRef={portalContainerRef}
                  showAccessIcon
                  showDetailActions={showPanelDetailActions}
                  isCopyPending={isPanelCopyPending}
                  onMakeCopy={onMakeCopy}
                  onSaveInlineToRoster={onSaveInlineToRoster}
                  onClose={() => setPanelOpen(false)}
                >
                  {panelBody}
                </AgentRosterDrawer>
              </>
            )}
          </>
        ) : (
          <div className="flex h-13 w-full min-w-0 items-center gap-2 rounded-[10px] border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg py-2 ps-2 pe-4 text-start shadow-xs shadow-shadow-shadow-3">
            {agentContent}
          </div>
        )
      ) : isPending || agentId ? (
        <div
          aria-busy="true"
          className="flex h-13 w-full min-w-0 items-center gap-2 rounded-[10px] border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg py-2 ps-2 pe-4 text-start shadow-xs shadow-shadow-shadow-3"
        >
          {loadingContent}
        </div>
      ) : (
        <div className="flex h-13 w-full min-w-0 items-center gap-2 rounded-[10px] border-[0.5px] border-state-destructive-border bg-components-panel-on-panel-item-bg py-2 ps-2 pe-4 text-start shadow-xs shadow-shadow-shadow-3">
          <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-state-destructive-hover text-text-destructive">
            <span aria-hidden className="i-ri-error-warning-line size-4" />
          </span>
          <span className="min-w-0 flex-1 truncate system-sm-medium text-text-destructive">
            {rosterRequiredMessage}
          </span>
        </div>
      )}
    </div>
  )
}
