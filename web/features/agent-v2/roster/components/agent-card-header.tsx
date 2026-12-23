import type { AppIconProps } from '@/app/components/base/app-icon'
import AppIcon from '@/app/components/base/app-icon'
import {
  ResourceCardHeader,
  ResourceCardHeading,
  ResourceCardSubtitle,
  ResourceCardTitle,
} from '@/app/components/base/resource-card'

export function AgentCardHeader({
  icon,
  iconFallback,
  name,
  nameId,
  role,
}: {
  icon: AppIconProps['icon']
  iconFallback?: AppIconProps['fallback']
  name: string
  nameId: string
  role?: string | null
}) {
  return (
    <ResourceCardHeader className="ps-3.5 pt-3.5">
      <AppIcon size="xl" shape="circle" icon={icon} fallback={iconFallback} />
      <ResourceCardHeading>
        <ResourceCardTitle id={nameId}>{name}</ResourceCardTitle>
        <ResourceCardSubtitle>{role}</ResourceCardSubtitle>
      </ResourceCardHeading>
    </ResourceCardHeader>
  )
}
