import type { AgentAppDetailWithSite } from '@dify/contracts/api/console/agent/types.gen'
import type { ButtonProps } from '@langgenius/dify-ui/button'
import type { DialogPopupProps, DialogPortalProps } from '@langgenius/dify-ui/dialog'
import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  DialogClose,
  DialogPopup,
  DialogPortal,
  DialogTitle,
  DialogViewport,
} from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useAtomValue } from 'jotai'
import { Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { getAgentACLCapabilities } from '@/features/agent-v2/acl'
import { resourceAccessConfigAvailableAtom } from '@/features/system-features/state'
import { EditInConsoleLink } from './edit-in-console-link'
import { InlineAgentLoading } from './inline-agent-loading'

export type AgentRosterDetailDialogContentProps = Omit<DialogPopupProps, 'children'> & {
  agent: AgentAppDetailWithSite
  children?: ReactNode
  container: DialogPortalProps['container']
  isCopyPending?: ButtonProps['loading']
  onMakeCopy?: ButtonProps['onClick']
}

export function AgentRosterDetailDialogContent({
  agent,
  children,
  className,
  container,
  isCopyPending = false,
  style,
  onMakeCopy,
  ...props
}: AgentRosterDetailDialogContentProps) {
  const { t } = useTranslation(['workflowAgent', 'common'])
  const resourceAccessConfigAvailable = useAtomValue(resourceAccessConfigAvailableAtom)
  const canConfigureAgent = getAgentACLCapabilities(agent.permission_keys, {
    resourceAccessConfigAvailable,
  }).canConfigure

  return (
    <DialogPortal container={container}>
      {/* Portaled into the node panel to inherit --workflow-node-panel-width/right; keep above sibling panel controls. */}
      <DialogViewport className="pointer-events-none z-50">
        <DialogPopup
          className={(state) =>
            cn(
              'pointer-events-auto fixed top-14 bottom-1 flex min-h-0 max-w-[calc(100vw-2rem)] flex-col overflow-hidden rounded-2xl bg-components-panel-bg text-text-primary shadow-2xl ring-[0.5px] shadow-shadow-shadow-5 ring-divider-subtle',
              'transition-[translate] duration-200 data-ending-style:translate-x-full data-starting-style:translate-x-full motion-reduce:transition-none',
              typeof className === 'function' ? className(state) : className,
            )
          }
          style={(state) => ({
            right: 'var(--workflow-node-panel-right, 4px)',
            width: 'var(--workflow-node-panel-width, 400px)',
            ...(typeof style === 'function' ? style(state) : style),
          })}
          {...props}
        >
          <header className="flex h-27 shrink-0 flex-col gap-3 border-b border-divider-subtle bg-components-panel-bg py-3 ps-3 pe-4">
            <div className="flex min-w-0 items-start justify-between">
              <div className="flex h-10 min-w-0 flex-1 items-center gap-2 px-0.5 py-0.5">
                <AppIcon size="medium" className="size-9" icon={agent} />
                <div className="flex min-w-0 flex-1 flex-col gap-0.5 py-px">
                  <div className="flex min-w-0 items-center gap-1">
                    <DialogTitle className="sr-only">{agent.name}</DialogTitle>
                    <span
                      aria-hidden="true"
                      className="truncate system-sm-medium text-text-secondary"
                    >
                      {agent.name}
                    </span>
                    <span
                      aria-hidden
                      className="i-ri-lock-line size-3 shrink-0 text-text-tertiary"
                    />
                  </div>
                  {agent.role && (
                    <p className="truncate system-xs-regular text-text-tertiary">{agent.role}</p>
                  )}
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-1 py-1">
                <DialogClose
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
            <div className="flex h-8 gap-2 ps-1">
              {canConfigureAgent && <EditInConsoleLink agentId={agent.id} />}
              <Button
                variant="secondary"
                size="md"
                className="min-w-0 flex-1 px-3"
                loading={isCopyPending}
                onClick={onMakeCopy}
              >
                <span aria-hidden className="i-ri-file-copy-2-line size-4 shrink-0" />
                <span className="truncate">
                  {t(($) => $['nodes.agent.roster.makeCopy'], { ns: 'workflowAgent' })}
                </span>
              </Button>
            </div>
          </header>
          <div
            role="region"
            aria-label={t(($) => $['nodes.agent.roster.panelLabel'], {
              ns: 'workflowAgent',
              name: agent.name,
            })}
            className="min-h-0 flex-1 overflow-hidden bg-components-panel-bg"
          >
            <Suspense fallback={<InlineAgentLoading />}>
              {children ?? <div className="h-full min-h-80 bg-components-panel-bg" />}
            </Suspense>
          </div>
        </DialogPopup>
      </DialogViewport>
    </DialogPortal>
  )
}
