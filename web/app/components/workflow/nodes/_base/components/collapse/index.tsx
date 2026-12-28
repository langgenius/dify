import type {
  CollapsiblePanelProps,
  CollapsibleProps,
  CollapsibleTriggerProps,
} from '@langgenius/dify-ui/collapsible'
import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'

type CollapseProps = Omit<CollapsibleProps, 'open' | 'onOpenChange'> & {
  collapsed?: boolean
  onCollapse?: (collapsed: boolean) => void
}

export function Collapse({ collapsed, onCollapse, ...props }: CollapseProps) {
  return (
    <Collapsible
      open={collapsed === undefined ? undefined : !collapsed}
      onOpenChange={(open) => onCollapse?.(!open)}
      {...props}
    />
  )
}

type CollapseHeaderProps = {
  children: ReactNode
}

export function CollapseHeader({ children }: CollapseHeaderProps) {
  return <div className="group/collapse flex items-center gap-0.5">{children}</div>
}

type CollapseActionsProps = {
  children: ReactNode
}

export function CollapseActions({ children }: CollapseActionsProps) {
  return <div className="ms-auto shrink-0">{children}</div>
}

type CollapseTriggerProps = Omit<CollapsibleTriggerProps, 'className'> & {
  className?: string
}

export function CollapseTrigger({ className, ...props }: CollapseTriggerProps) {
  return (
    <CollapsibleTrigger
      className={cn(
        'group/collapse ms-4 flex h-6 min-h-0 min-w-0 shrink-0 touch-manipulation items-center justify-start gap-0 rounded-md text-start system-sm-medium text-text-secondary select-none hover:not-data-disabled:text-text-secondary data-disabled:cursor-not-allowed data-disabled:text-text-disabled data-panel-open:text-text-secondary',
        className,
      )}
      {...props}
    />
  )
}

type CollapseTitleProps = {
  children: ReactNode
  className?: string
  id?: string
}

export function CollapseTitle({ children, className, id }: CollapseTitleProps) {
  return (
    <span
      id={id}
      className={cn('min-w-0 truncate system-sm-semibold-uppercase text-text-secondary', className)}
    >
      {children}
    </span>
  )
}

export function CollapseIndicator() {
  return (
    <span
      aria-hidden="true"
      className="i-custom-vender-solid-general-arrow-down-round-fill size-4 -rotate-90 cursor-pointer text-text-quaternary transition-transform group-hover/collapse:text-text-secondary group-data-panel-open/collapse:rotate-0 motion-reduce:transition-none"
    />
  )
}

export function CollapseContent({ className, ...props }: CollapsiblePanelProps) {
  return <CollapsiblePanel className={cn(className)} {...props} />
}

type FieldCollapseProps = {
  title: string
  titleId?: string
  help?: ReactNode
  children: ReactNode
  collapsed?: boolean
  onCollapse?: (collapsed: boolean) => void
  actions?: ReactNode
}

export function FieldCollapse({
  title,
  titleId,
  help,
  children,
  collapsed,
  onCollapse,
  actions,
}: FieldCollapseProps) {
  return (
    <div className="py-4">
      <Collapse collapsed={collapsed} onCollapse={onCollapse}>
        <CollapseHeader>
          <CollapseTrigger>
            <CollapseTitle id={titleId}>{title}</CollapseTitle>
            <CollapseIndicator />
          </CollapseTrigger>
          {help}
          {actions != null && <CollapseActions>{actions}</CollapseActions>}
        </CollapseHeader>
        <CollapseContent>
          <div className="px-4">{children}</div>
        </CollapseContent>
      </Collapse>
    </div>
  )
}
