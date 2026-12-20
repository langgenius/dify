'use client'

import type { ComponentType } from 'react'
import type { IntegrationSection } from './routes'
import { cn } from '@langgenius/dify-ui/cn'
import Link from '@/next/link'
import { buildIntegrationPath } from './routes'
import {
  integrationSidebarActiveNavItemClassName,
  integrationSidebarDisabledNavItemClassName,
  integrationSidebarInactiveNavItemClassName,
  integrationSidebarNavItemClassName,
} from './sidebar-nav-item-styles'

type IconComponent = ComponentType<{ className?: string }>

export type IntegrationSidebarNavItemData = {
  activeIcon?: IconComponent | string
  className?: string
  disabled?: boolean
  icon: IconComponent | string
  iconClassName?: string
  label: string
  section?: IntegrationSection
  stepByStepTourTarget?: string
}

export function IntegrationNavIcon({
  className = 'size-4',
  icon,
}: {
  className?: string
  icon: IconComponent | string
}) {
  if (typeof icon === 'string') return <span className={cn(className, icon)} />

  const Icon = icon
  return <Icon className={className} />
}

const StepByStepTourTargetAnchor = ({ target }: { target?: string }) => {
  if (!target) return null

  return (
    <span
      aria-hidden="true"
      className="pointer-events-none absolute inset-y-1 inset-s-0 inset-e-0"
      data-step-by-step-tour-target={target}
    />
  )
}

type IntegrationSidebarNavItemProps = {
  className?: string
  item: IntegrationSidebarNavItemData
  onSelect?: (section: IntegrationSection) => void
  section: IntegrationSection
}

export function IntegrationSidebarNavItem({
  className: classNameProp,
  item,
  onSelect,
  section,
}: IntegrationSidebarNavItemProps) {
  const isActive = item.section === section
  const icon = isActive && item.activeIcon ? item.activeIcon : item.icon

  const className = cn(
    integrationSidebarNavItemClassName,
    item.stepByStepTourTarget && 'relative',
    isActive
      ? integrationSidebarActiveNavItemClassName
      : integrationSidebarInactiveNavItemClassName,
    item.className,
    classNameProp,
  )

  if (!item.section) {
    return (
      <div
        className={cn(
          integrationSidebarNavItemClassName,
          integrationSidebarDisabledNavItemClassName,
          item.stepByStepTourTarget && 'relative',
          item.className,
          classNameProp,
        )}
        aria-disabled="true"
      >
        <StepByStepTourTargetAnchor target={item.stepByStepTourTarget} />
        <span aria-hidden className="flex size-5 shrink-0 items-center justify-center">
          <IntegrationNavIcon icon={item.icon} className={item.iconClassName} />
        </span>
        <span className="min-w-0 truncate" title={item.label}>
          {item.label}
        </span>
      </div>
    )
  }

  const content = (
    <>
      <span aria-hidden className="flex size-5 shrink-0 items-center justify-center">
        <IntegrationNavIcon icon={icon} className={item.iconClassName} />
      </span>
      <span className="min-w-0 truncate" title={item.label}>
        {item.label}
      </span>
    </>
  )

  if (onSelect) {
    return (
      <button
        type="button"
        aria-current={isActive ? 'true' : undefined}
        className={cn('border-none bg-transparent', className)}
        onClick={() => onSelect(item.section!)}
      >
        <StepByStepTourTargetAnchor target={item.stepByStepTourTarget} />
        {content}
      </button>
    )
  }

  return (
    <Link
      href={buildIntegrationPath(item.section)}
      aria-current={isActive ? 'page' : undefined}
      className={className}
    >
      <StepByStepTourTargetAnchor target={item.stepByStepTourTarget} />
      {content}
    </Link>
  )
}
