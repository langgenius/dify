import { cn } from '@langgenius/dify-ui/cn'
import { FileTreeIcon } from '@langgenius/dify-ui/file-tree'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { use } from 'react'
import { RosterReferenceBlockContext } from './context'
import {
  getRosterReferenceFileIconType,
  getRosterReferenceIconClassName,
  parseRosterReferenceToken,
} from './utils'

type RosterReferenceBlockComponentProps = {
  text: string
}

const RosterReferenceBlockComponent = ({ text }: RosterReferenceBlockComponentProps) => {
  const rosterReferenceBlock = use(RosterReferenceBlockContext)
  const token = parseRosterReferenceToken(text)

  if (!token) return null

  const isKnowledge = token.kind === 'knowledge'
  const customIcon = rosterReferenceBlock?.renderIcon?.(token)
  const warning = rosterReferenceBlock?.getWarning?.(token)
  const warningBorder =
    token.kind === 'agent'
      ? 'border-state-warning-active'
      : 'border-components-badge-status-light-warning-halo'
  const defaultIcon =
    token.kind === 'file' ? (
      <FileTreeIcon type={getRosterReferenceFileIconType(token.label)} className="size-4" />
    ) : (
      <span
        className={cn(
          isKnowledge ? 'size-3.5' : 'size-3.5 shrink-0',
          getRosterReferenceIconClassName(token),
        )}
      />
    )

  const tokenBlock = (
    <span
      contentEditable={false}
      data-roster-reference-kind={token.kind}
      data-roster-reference-id={token.id}
      data-roster-reference-warning={warning ? true : undefined}
      className={cn(
        'inline-flex h-5 min-w-4.5 items-center gap-0.5 overflow-hidden rounded-[5px] border py-px ps-px pe-1 align-middle shadow-xs shadow-shadow-shadow-3',
        warning
          ? ['bg-state-warning-hover', warningBorder]
          : 'border-state-accent-hover-alt bg-state-accent-hover',
      )}
    >
      <span
        aria-hidden
        className={cn(
          'inline-flex size-4 shrink-0 items-center justify-center rounded-[5px] border-[0.5px] border-divider-subtle bg-background-default-dodge',
          token.kind === 'cli_tool' && 'border-divider-regular bg-text-tertiary',
          isKnowledge &&
            'border-divider-subtle bg-util-colors-green-green-500 p-0.75 text-text-primary-on-surface shadow-xs shadow-shadow-shadow-3',
        )}
      >
        {customIcon || defaultIcon}
      </span>
      <span
        className={cn(
          'max-w-48 truncate system-xs-medium',
          warning ? 'text-text-warning' : 'text-text-accent',
        )}
      >
        {rosterReferenceBlock?.getLabel?.(token) ?? token.label}
      </span>
      {warning && (
        <span aria-hidden className="i-ri-alert-fill size-3 shrink-0 text-text-warning" />
      )}
    </span>
  )

  if (!warning) return tokenBlock

  return (
    <Tooltip>
      <TooltipTrigger render={tokenBlock} />
      <TooltipContent>{warning}</TooltipContent>
    </Tooltip>
  )
}

export default RosterReferenceBlockComponent
