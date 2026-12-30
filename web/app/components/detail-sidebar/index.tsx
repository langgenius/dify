import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useHotkey } from '@tanstack/react-hotkeys'
import { useAtomValue, useSetAtom } from 'jotai'
import { useState } from 'react'
import { useLocation } from 'react-router'
import AccountSection from '@/app/components/main-nav/components/account-section'
import ContactSupport from '@/app/components/main-nav/components/contact-support'
import { EnvironmentBadge } from '@/app/components/main-nav/components/environment-badge'
import HelpMenu from '@/app/components/main-nav/components/help-menu'
import { DETAIL_SIDEBAR_TOGGLE_HOTKEY } from './hotkeys'
import { detailSidebarModeAtom, setDetailSidebarModeAtom } from './state'

type DetailSidebarRenderProps = {
  expand: boolean
  onToggle: () => void
}

type DetailSidebarFrameProps = {
  className?: string
  /** The page needs the width. The sidebar starts collapsed there and the preference is kept. */
  pageNeedsRoom?: boolean
  renderTop: (props: DetailSidebarRenderProps) => ReactNode
  renderSection: (props: Pick<DetailSidebarRenderProps, 'expand'>) => ReactNode
}

type SidebarView = 'collapsed' | 'preview' | 'expanded'

const secondarySidebarHelpTriggerIcon = (
  <span aria-hidden className="i-ri-question-line size-4 shrink-0" />
)

function SecondarySidebarHelpMenu({ triggerClassName }: { triggerClassName?: string }) {
  return (
    <HelpMenu
      triggerIcon={secondarySidebarHelpTriggerIcon}
      triggerSize="lg"
      triggerClassName={triggerClassName}
    />
  )
}

export function DetailSidebarFrame({
  className,
  pageNeedsRoom = false,
  renderTop,
  renderSection,
}: DetailSidebarFrameProps) {
  const compact = useMediaQuery('(width < 48rem)', {})
  const storedMode = useAtomValue(detailSidebarModeAtom)
  const setStoredMode = useSetAtom(setDetailSidebarModeAtom)
  const { pathname } = useLocation()
  const collapsedByDefault = compact || pageNeedsRoom
  const [expandedOn, setExpandedOn] = useState<{ pathname: string; compact: boolean } | null>(null)
  if (!collapsedByDefault && expandedOn) setExpandedOn(null)
  const [hoverPreviewOpen, setHoverPreviewOpen] = useState(false)
  const closePreviewTimeout = useTimeout()
  if (compact && hoverPreviewOpen) setHoverPreviewOpen(false)
  const expanded = collapsedByDefault
    ? expandedOn?.pathname === pathname && expandedOn.compact === compact
    : storedMode === 'expand'
  const sidebarView: SidebarView = expanded
    ? 'expanded'
    : !compact && hoverPreviewOpen
      ? 'preview'
      : 'collapsed'
  const visibleExpanded = sidebarView !== 'collapsed'
  const overlayExpanded = sidebarView === 'preview' || (compact && expanded)

  function handleToggleDetailNavigation() {
    setHoverPreviewOpen(false)
    if (collapsedByDefault) setExpandedOn(expanded ? null : { pathname, compact })
    else setStoredMode(expanded ? 'collapse' : 'expand')
  }

  function cancelClosePreview() {
    closePreviewTimeout.clear()
  }

  function openHoverPreview() {
    if (compact || expanded) return

    cancelClosePreview()
    setHoverPreviewOpen(true)
  }

  function closeHoverPreview() {
    closePreviewTimeout.start(120, () => {
      setHoverPreviewOpen(false)
    })
  }

  useHotkey(
    DETAIL_SIDEBAR_TOGGLE_HOTKEY,
    (event) => {
      if (event.defaultPrevented) return

      event.preventDefault()
      event.stopPropagation()
      if (event.repeat) return
      handleToggleDetailNavigation()
    },
    {
      ignoreInputs: true,
      preventDefault: false,
      stopPropagation: false,
    },
  )

  return (
    <div
      className={cn(
        'relative flex h-full w-16 min-w-0 shrink-0 bg-background-body p-1 transition-[width] motion-reduce:transition-none',
        !compact && 'data-[sidebar-view=expanded]:w-62',
        className,
      )}
      data-sidebar-view={sidebarView}
      onMouseEnter={cancelClosePreview}
      onMouseLeave={sidebarView === 'preview' ? closeHoverPreview : undefined}
    >
      <div
        className={cn(
          'flex min-h-0 w-14 shrink-0 flex-col overflow-hidden rounded-lg bg-components-panel-bg',
          'data-visible-expanded:z-40 data-visible-expanded:w-60',
          'data-overlay:absolute data-overlay:inset-y-1 data-overlay:inset-s-1',
          'data-overlay:bg-components-panel-bg-blur data-overlay:shadow-[0px_12px_16px_0px_var(--color-shadow-shadow-5),0px_4px_6px_0px_var(--color-shadow-shadow-1)] data-overlay:backdrop-blur-[5px]',
        )}
        data-visible-expanded={visibleExpanded || undefined}
        data-overlay={overlayExpanded || undefined}
      >
        <div className="flex min-h-0 flex-1 flex-col" onMouseEnter={openHoverPreview}>
          {renderTop({
            expand: visibleExpanded,
            onToggle: handleToggleDetailNavigation,
          })}
          {renderSection({
            expand: visibleExpanded,
          })}
          {visibleExpanded && <EnvironmentBadge />}
        </div>
        <ContactSupport placement="sidebar" compact={!visibleExpanded} showDivider />
        <div
          className={cn(
            'flex w-full shrink-0 flex-col items-center gap-0.5 rounded-lg px-2 pt-1 pb-3',
            'data-visible-expanded:flex-row data-visible-expanded:justify-between data-visible-expanded:gap-0 data-visible-expanded:p-3',
          )}
          data-visible-expanded={visibleExpanded || undefined}
        >
          {!visibleExpanded ? (
            <>
              <SecondarySidebarHelpMenu triggerClassName="mb-2" />
              <AccountSection compact />
            </>
          ) : (
            <>
              <div className="flex min-w-0 items-center gap-1 overflow-hidden">
                <AccountSection />
              </div>
              <SecondarySidebarHelpMenu />
            </>
          )}
        </div>
      </div>
    </div>
  )
}
