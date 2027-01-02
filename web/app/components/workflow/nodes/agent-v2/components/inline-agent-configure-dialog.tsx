import type { DialogContentProps } from '@langgenius/dify-ui/dialog'
import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import {
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { InlineAgentLoading } from './inline-agent-loading'

export type InlineAgentConfigureDialogContentProps = Omit<DialogContentProps, 'children'> & {
  agentName: string
  children?: ReactNode
}

export function InlineAgentConfigureDialogContent({
  agentName,
  children,
  className,
  ...props
}: InlineAgentConfigureDialogContentProps) {
  const { t } = useTranslation(['workflowAgent', 'common'])

  return (
    <DialogContent
      className={(state) =>
        cn(
          'h-190 w-280 overflow-hidden',
          typeof className === 'function' ? className(state) : className,
        )
      }
      {...props}
    >
      <DialogTitle className="sr-only">{agentName}</DialogTitle>
      <DialogDescription className="sr-only">
        {t(($) => $['nodes.agent.roster.inlineSetup.description'], { ns: 'workflowAgent' })}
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
  )
}
