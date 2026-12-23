import type { ReactNode } from 'react'
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from '@langgenius/dify-ui/breadcrumb'
import { Button } from '@langgenius/dify-ui/button'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import { createContext, use, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { CallPanelFallbackContext, CallPanelTargetContext } from './context'

type Ancestor = { id: string; label: string; back: () => void }
const PathContext = createContext<{ title: string; ancestors: Ancestor[] } | null>(null)

export function CallPanelHost({ children }: { children: ReactNode }) {
  const [target, setTarget] = useState<HTMLDivElement | null>(null)
  // Each level stays mounted with its own query and disclosure state. Only the
  // last sibling is visible, even when the trigger lives inside another card.
  return (
    <CallPanelTargetContext value={target}>
      <div ref={setTarget} className="[&>*:not(:last-child)]:hidden">
        <div>{children}</div>
      </div>
    </CallPanelTargetContext>
  )
}

function CallBreadcrumbs({ ancestors, title }: { ancestors: Ancestor[]; title: string }) {
  const { t } = useTranslation(['agentV2', 'common'])
  const root = ancestors[0]!
  const parent = ancestors.length > 1 ? ancestors.at(-1) : undefined
  const middle = ancestors.slice(1, -1)
  return (
    <Breadcrumb aria-label={t(($) => $['subagentCalls.title'])} className="px-3 pt-3">
      <BreadcrumbList className="gap-1">
        <BreadcrumbItem className="shrink-0">
          <Button
            variant="ghost"
            size="sm"
            className="gap-0.5 px-1 system-xs-medium text-text-tertiary"
            onClick={root.back}
          >
            <span aria-hidden className="i-ri-arrow-left-line size-3.5 rtl:rotate-180" />
            {root.label}
          </Button>
        </BreadcrumbItem>
        {middle.length > 0 && (
          <>
            <BreadcrumbSeparator />
            <BreadcrumbItem className="shrink-0">
              <Menu>
                <MenuTrigger
                  render={
                    <IconButton
                      aria-label={t(($) => $['operation.more'], { ns: 'common' })}
                      size="sm"
                    >
                      <span aria-hidden className="i-ri-more-fill size-4" />
                    </IconButton>
                  }
                />
                <MenuContent>
                  {middle.map(({ id, label, back }) => (
                    <MenuItem key={id} onClick={back}>
                      {label}
                    </MenuItem>
                  ))}
                </MenuContent>
              </Menu>
            </BreadcrumbItem>
          </>
        )}
        {parent && (
          <>
            <BreadcrumbSeparator />
            <BreadcrumbItem>
              <Button
                variant="ghost"
                size="sm"
                className="min-w-0 px-1 system-xs-medium text-text-tertiary"
                onClick={parent.back}
              >
                <span className="truncate">{parent.label}</span>
              </Button>
            </BreadcrumbItem>
          </>
        )}
        <BreadcrumbItem className="sr-only">
          <BreadcrumbPage>{title}</BreadcrumbPage>
        </BreadcrumbItem>
      </BreadcrumbList>
    </Breadcrumb>
  )
}

export function CallPanelEntry({
  target,
  title,
  icon,
  trigger,
  className,
  children,
}: {
  target: HTMLDivElement
  title: string
  icon: ReactNode
  trigger: ReactNode
  className: string
  children: ReactNode
}) {
  const { t } = useTranslation(['runLog'])
  const path = use(PathContext)
  const fallback = use(CallPanelFallbackContext)
  const blocked = Boolean(fallback)
  const id = useId()
  const [open, setOpen] = useState(false)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const lastFocusRef = useRef<HTMLElement | null>(null)
  const returningRef = useRef(false)
  useLayoutEffect(() => {
    if (blocked) return
    if (open) {
      if (!returningRef.current) headingRef.current?.focus()
      else if (document.activeElement === document.body) {
        const previous = lastFocusRef.current
        if (previous?.isConnected) previous.focus()
        else headingRef.current?.focus()
      }
    } else if (returningRef.current) buttonRef.current?.focus()
    returningRef.current = open
  }, [open, blocked])

  const currentPath = useMemo(
    () => ({
      title,
      ancestors: [
        ...(path?.ancestors ?? []),
        { id, label: path?.title ?? t(($) => $.tracing), back: () => setOpen(false) },
      ],
    }),
    [id, path, t, title],
  )
  return (
    <>
      <Button
        ref={buttonRef}
        hidden={blocked}
        variant="tertiary"
        className={className}
        onClick={() => setOpen(true)}
      >
        {trigger}
      </Button>
      {open &&
        createPortal(
          <PathContext value={currentPath}>
            <div>
              {fallback}
              <div
                hidden={blocked}
                onFocusCapture={(event) => {
                  if (event.currentTarget.contains(event.target))
                    lastFocusRef.current = event.target
                }}
              >
                <CallBreadcrumbs ancestors={currentPath.ancestors} title={title} />
                <h3
                  ref={headingRef}
                  tabIndex={-1}
                  className="flex items-center gap-2 px-4 pt-4 system-md-semibold text-text-primary focus-visible:outline-1 focus-visible:-outline-offset-2 focus-visible:outline-components-input-border-active"
                >
                  {icon}
                  <span className="min-w-0 wrap-anywhere">{title}</span>
                </h3>
                <div className="flex flex-col gap-2 p-2">{children}</div>
              </div>
            </div>
          </PathContext>,
          target,
        )}
    </>
  )
}
