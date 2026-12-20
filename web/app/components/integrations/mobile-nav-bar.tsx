'use client'

import type { MouseEvent, RefCallback } from 'react'
import type { IntegrationSection } from './routes'
import type { IntegrationSidebarNavItemData } from './sidebar-nav-item'
import { cn } from '@langgenius/dify-ui/cn'
// oxlint-disable-next-line no-restricted-imports -- Mobile integrations navigation uses a swipe-down bottom sheet.
import {
  Drawer,
  DrawerBackdrop,
  DrawerClose,
  DrawerContent,
  DrawerPopup,
  DrawerPortal,
  DrawerTitle,
  DrawerTrigger,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { useCallback, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import Link from '@/next/link'
import { useIntegrationNav } from './hooks/use-integration-nav'
import { buildIntegrationPath } from './routes'
import { IntegrationInstallActions, IntegrationUtilityActions } from './sidebar-actions'
import { IntegrationNavIcon } from './sidebar-nav-item'
import { ToolsDisclosureIcon } from './tools-disclosure-icon'

function isPlainLinkClick(event: MouseEvent) {
  if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
    return false
  return (
    event.target instanceof Element &&
    event.target.closest('a[href]:not([target="_blank"])') !== null
  )
}

const mobileNavItemBaseClassName =
  'flex min-h-11 w-full touch-manipulation items-center gap-2.5 rounded-xl px-3 py-2 text-start system-sm-medium outline-hidden -outline-offset-2 outline-state-accent-solid transition-colors duration-150 ease-out select-none focus-visible:outline-2 focus-visible:outline-solid motion-reduce:transition-none'

const mobileNavItemActiveClassName = 'bg-state-base-active system-sm-semibold text-text-primary'
const mobileNavItemInactiveClassName =
  'text-components-menu-item-text hover:bg-state-base-hover hover:text-components-menu-item-text-hover'
const mobileNavItemDisabledClassName = 'cursor-not-allowed text-components-menu-item-text-disabled'

type ActiveNavItemRef = RefCallback<HTMLAnchorElement | HTMLButtonElement>

function MobileBreadcrumbLabel({
  activeSectionLabel,
  integrationsTitle,
}: {
  activeSectionLabel: string
  integrationsTitle: string
}) {
  return (
    <>
      <span className="shrink-0 system-sm-medium text-text-tertiary">{integrationsTitle}</span>
      <span aria-hidden="true" className="shrink-0 text-text-quaternary">
        /
      </span>
      <span className="truncate system-sm-semibold text-text-primary" title={activeSectionLabel}>
        {activeSectionLabel}
      </span>
      <span
        aria-hidden="true"
        className="i-ri-arrow-down-s-line size-4 shrink-0 text-text-tertiary transition-transform duration-150 ease-out group-data-popup-open:rotate-180 motion-reduce:transition-none"
      />
    </>
  )
}

type MobileIntegrationNavItemProps = {
  activeRef: ActiveNavItemRef
  item: IntegrationSidebarNavItemData
  onSelect?: (section: IntegrationSection) => void
  section: IntegrationSection
}

function MobileIntegrationNavItem({
  activeRef,
  item,
  onSelect,
  section,
}: MobileIntegrationNavItemProps) {
  const isActive = item.section === section
  const icon = isActive && item.activeIcon ? item.activeIcon : item.icon
  const rowClassName = cn(
    mobileNavItemBaseClassName,
    isActive ? mobileNavItemActiveClassName : mobileNavItemInactiveClassName,
  )

  if (!item.section) {
    return (
      <div
        className={cn(mobileNavItemBaseClassName, mobileNavItemDisabledClassName)}
        aria-disabled="true"
      >
        <span aria-hidden="true" className="flex size-5 shrink-0 items-center justify-center">
          <IntegrationNavIcon icon={item.icon} className={item.iconClassName} />
        </span>
        <span className="min-w-0 flex-1 truncate">{item.label}</span>
      </div>
    )
  }

  const content = (
    <>
      <span
        aria-hidden="true"
        className={cn(
          'flex size-5 shrink-0 items-center justify-center',
          isActive ? 'text-text-accent' : 'text-text-tertiary',
        )}
      >
        <IntegrationNavIcon icon={icon} className={item.iconClassName} />
      </span>
      <span className="min-w-0 flex-1 truncate">{item.label}</span>
      {isActive && (
        <span
          aria-hidden="true"
          className="ms-auto i-ri-check-line size-4 shrink-0 text-text-accent"
        />
      )}
    </>
  )

  if (onSelect) {
    return (
      <button
        ref={isActive ? activeRef : undefined}
        type="button"
        aria-current={isActive ? 'true' : undefined}
        className={cn('border-none bg-transparent', rowClassName)}
        onClick={() => onSelect(item.section!)}
      >
        {content}
      </button>
    )
  }

  return (
    <Link
      ref={isActive ? activeRef : undefined}
      href={buildIntegrationPath(item.section)}
      aria-current={isActive ? 'page' : undefined}
      className={rowClassName}
    >
      {content}
    </Link>
  )
}

function MobileIntegrationNavList({
  activeRef,
  items,
  onSelect,
  section,
}: {
  activeRef: ActiveNavItemRef
  items: IntegrationSidebarNavItemData[]
  onSelect?: (section: IntegrationSection) => void
  section: IntegrationSection
}) {
  return items.map((item) => (
    <MobileIntegrationNavItem
      key={item.label}
      activeRef={activeRef}
      item={item}
      onSelect={onSelect}
      section={section}
    />
  ))
}

function IntegrationsMobileSheet({
  activeSectionLabel,
  integrationsTitle,
  onSectionChange,
  providerItem,
  remainingItems,
  section,
  toolItems,
}: {
  activeSectionLabel: string
  integrationsTitle: string
  onSectionChange?: (section: IntegrationSection) => void
  providerItem: IntegrationSidebarNavItemData
  remainingItems: IntegrationSidebarNavItemData[]
  section: IntegrationSection
  toolItems: IntegrationSidebarNavItemData[]
}) {
  const { t } = useTranslation(['navigation', 'common'])
  const mobileTitleId = useId()
  const toolsGroupId = useId()
  const activeNavItemRef = useRef<HTMLAnchorElement | HTMLButtonElement | null>(null)
  const setActiveNavItemRef = useCallback<ActiveNavItemRef>((node) => {
    activeNavItemRef.current = node
  }, [])
  const [navigationOpenedOn, setNavigationOpenedOn] = useState<{
    section: IntegrationSection
  } | null>(null)
  const navigationOpen = navigationOpenedOn?.section === section
  const breadcrumbLabel = `${integrationsTitle} / ${activeSectionLabel}`

  const handleSelectSection = (nextSection: IntegrationSection) => {
    setNavigationOpenedOn(null)
    onSectionChange?.(nextSection)
  }

  const handleDrawerContentClick = (event: MouseEvent) => {
    if (isPlainLinkClick(event)) setNavigationOpenedOn(null)
  }

  const itemSelectHandler = onSectionChange ? handleSelectSection : undefined

  return (
    <Drawer
      swipeDirection="down"
      open={navigationOpen}
      onOpenChange={(open) => setNavigationOpenedOn(open ? { section } : null)}
    >
      <DrawerTrigger
        render={
          <button
            type="button"
            aria-label={breadcrumbLabel}
            className="group relative -ms-1.5 inline-flex h-8 max-w-full min-w-0 touch-manipulation items-center gap-1.5 rounded-lg px-1.5 text-start transition-colors duration-150 ease-out select-none hover:bg-state-base-hover data-popup-open:bg-state-base-hover motion-reduce:transition-none pointer-coarse:after:absolute pointer-coarse:after:-inset-x-1 pointer-coarse:after:-inset-y-1.5 pointer-coarse:after:content-['']"
          />
        }
      >
        <MobileBreadcrumbLabel
          activeSectionLabel={activeSectionLabel}
          integrationsTitle={integrationsTitle}
        />
      </DrawerTrigger>
      <DrawerPortal>
        <DrawerBackdrop />
        <DrawerViewport>
          <DrawerPopup
            initialFocus={(openType) =>
              openType === 'keyboard' ? (activeNavItemRef.current ?? true) : true
            }
          >
            <div className="shrink-0 touch-none px-4 pt-2.5 pb-2 select-none">
              <div
                aria-hidden="true"
                className="mx-auto mb-2.5 h-1 w-10 shrink-0 rounded-full bg-state-base-handle"
              />
              <DrawerTitle id={mobileTitleId} className="system-md-semibold text-text-primary">
                {integrationsTitle}
              </DrawerTitle>
            </div>
            <DrawerContent className="scroll-py-2 px-3 pb-4" onClick={handleDrawerContentClick}>
              <nav aria-labelledby={mobileTitleId} className="space-y-0.5">
                <MobileIntegrationNavItem
                  activeRef={setActiveNavItemRef}
                  item={providerItem}
                  onSelect={itemSelectHandler}
                  section={section}
                />
                <div aria-hidden="true" className="my-1.5 h-px bg-divider-subtle" />
                <div role="group" aria-labelledby={toolsGroupId}>
                  <div
                    id={toolsGroupId}
                    className="flex items-center gap-2 px-2.5 py-1.5 system-xs-medium-uppercase text-text-tertiary select-none"
                  >
                    <ToolsDisclosureIcon className="h-3.5 w-3 shrink-0" />
                    <span>{t(($) => $['menus.tools'], { ns: 'navigation' })}</span>
                  </div>
                  <div className="relative ms-4 space-y-0.5 ps-3 before:absolute before:inset-y-1 before:inset-s-0 before:w-px before:bg-divider-regular">
                    <MobileIntegrationNavList
                      activeRef={setActiveNavItemRef}
                      items={toolItems}
                      onSelect={itemSelectHandler}
                      section={section}
                    />
                  </div>
                </div>
                <div aria-hidden="true" className="my-1.5 h-px bg-divider-subtle" />
                <MobileIntegrationNavList
                  activeRef={setActiveNavItemRef}
                  items={remainingItems}
                  onSelect={itemSelectHandler}
                  section={section}
                />
              </nav>
            </DrawerContent>
            <DrawerClose tabIndex={-1} className="sr-only">
              {t(($) => $['operation.close'], { ns: 'common' })}
            </DrawerClose>
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>
  )
}

type IntegrationsMobileBarProps = {
  mountInteractive: boolean
  onSectionChange?: (section: IntegrationSection) => void
  onSwitchToMarketplace: () => void
  section: IntegrationSection
}

export function IntegrationsMobileBar({
  mountInteractive,
  onSectionChange,
  onSwitchToMarketplace,
  section,
}: IntegrationsMobileBarProps) {
  const { t } = useTranslation(['navigation'])
  const { activeItem, integrationHeader, providerItem, remainingItems, toolItems } =
    useIntegrationNav(section)
  const integrationsTitle = t(($) => $['mainNav.integrations'], { ns: 'navigation' })
  const activeSectionLabel = integrationHeader?.title ?? activeItem?.label ?? integrationsTitle

  return (
    <div className="flex min-h-11 shrink-0 items-center justify-between gap-2 border-b border-divider-burn px-3 py-1 md:hidden">
      <div className="flex min-w-0 flex-1 items-center">
        {mountInteractive ? (
          <IntegrationsMobileSheet
            activeSectionLabel={activeSectionLabel}
            integrationsTitle={integrationsTitle}
            onSectionChange={onSectionChange}
            providerItem={providerItem}
            remainingItems={remainingItems}
            section={section}
            toolItems={toolItems}
          />
        ) : (
          <div className="-ms-1.5 inline-flex h-8 max-w-full min-w-0 items-center gap-1.5 rounded-lg px-1.5 text-start">
            <MobileBreadcrumbLabel
              activeSectionLabel={activeSectionLabel}
              integrationsTitle={integrationsTitle}
            />
          </div>
        )}
      </div>
      {mountInteractive && (
        <div className="flex shrink-0 items-center gap-1.5 empty:hidden">
          <IntegrationInstallActions
            layout="toolbar"
            onSwitchToMarketplace={onSwitchToMarketplace}
            section={section}
          />
          <IntegrationUtilityActions layout="toolbar" section={section} />
        </div>
      )}
    </div>
  )
}
