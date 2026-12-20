'use client'

import type { IntegrationSection } from './routes'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useRouter } from '@/next/navigation'
import { useIntegrationNav } from './hooks/use-integration-nav'
import { buildIntegrationPath, toolCategoryBySection } from './routes'
import { IntegrationSidebarNavItem } from './sidebar-nav-item'
import {
  integrationSidebarInactiveNavItemClassName,
  integrationSidebarNavItemClassName,
} from './sidebar-nav-item-styles'
import { ToolsDisclosureIcon } from './tools-disclosure-icon'

type IntegrationsDesktopNavProps = {
  onSectionChange?: (section: IntegrationSection) => void
  reserveInstallActionSlot: boolean
  section: IntegrationSection
  titleId: string
}

const toolsNavItemClassName = cn(
  integrationSidebarNavItemClassName,
  integrationSidebarInactiveNavItemClassName,
  'group/collapsible',
)

export function IntegrationsDesktopNav({
  onSectionChange,
  reserveInstallActionSlot,
  section,
  titleId,
}: IntegrationsDesktopNavProps) {
  const { t } = useTranslation(['navigation'])
  const router = useRouter()
  const { providerItem, remainingItems, toolItems } = useIntegrationNav(section)

  const isToolSection = Boolean(toolCategoryBySection[section])
  const [isToolsExpanded, setIsToolsExpanded] = useState(isToolSection)
  const [wasToolSection, setWasToolSection] = useState(isToolSection)
  if (wasToolSection !== isToolSection) {
    setWasToolSection(isToolSection)
    if (isToolSection) setIsToolsExpanded(true)
  }

  const handleToolsOpenChange = (open: boolean) => {
    setIsToolsExpanded(open)
    if (!open || section === 'builtin') return
    if (onSectionChange) {
      onSectionChange('builtin')
      return
    }
    router.push(buildIntegrationPath('builtin'))
  }

  return (
    <div className="hidden min-h-0 w-46 flex-1 flex-col pb-4 md:flex">
      <nav
        aria-labelledby={titleId}
        className={cn('shrink-0 space-y-px', reserveInstallActionSlot ? 'mt-6.5' : 'mt-0.5 py-4')}
      >
        <IntegrationSidebarNavItem
          item={providerItem}
          onSelect={onSectionChange}
          section={section}
        />
        <Collapsible open={isToolsExpanded} onOpenChange={handleToolsOpenChange}>
          <CollapsibleTrigger
            className={cn(
              toolsNavItemClassName,
              'min-h-8 touch-manipulation justify-between border-none bg-transparent select-none data-panel-open:text-components-menu-item-text',
            )}
          >
            <span aria-hidden="true" className="flex size-5 shrink-0 items-center justify-center">
              <ToolsDisclosureIcon className="h-3.5 w-3 group-hover/collapsible:hidden group-focus-visible/collapsible:hidden" />
              <span className="i-ri-arrow-down-s-line hidden size-4 transition-transform duration-100 ease-out group-hover/collapsible:inline-block group-focus-visible/collapsible:inline-block group-data-panel-open/collapsible:rotate-180 motion-reduce:transition-none" />
            </span>
            <span className="min-w-0 flex-1 truncate">
              {t(($) => $['menus.tools'], { ns: 'navigation' })}
            </span>
          </CollapsibleTrigger>
          <CollapsiblePanel className="relative space-y-px before:absolute before:inset-s-[17.5px] before:-top-px before:bottom-0 before:w-px before:bg-divider-regular">
            {toolItems.map((item) => (
              <IntegrationSidebarNavItem
                key={item.label}
                className="ps-8"
                item={item}
                onSelect={onSectionChange}
                section={section}
              />
            ))}
          </CollapsiblePanel>
        </Collapsible>
        {remainingItems.map((item) => (
          <IntegrationSidebarNavItem
            key={item.label}
            item={item}
            onSelect={onSectionChange}
            section={section}
          />
        ))}
      </nav>
    </div>
  )
}
