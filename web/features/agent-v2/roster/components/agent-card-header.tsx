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
  role,
}: {
  icon: AppIconProps['icon']
  iconFallback?: AppIconProps['fallback']
  name: string
  role?: string | null
}) {
  return (
    <ResourceCardHeader>
      <AppIcon size="xl" shape="circle" icon={icon} fallback={iconFallback} />
      <ResourceCardHeading>
        <ResourceCardTitle>{name}</ResourceCardTitle>
        <ResourceCardSubtitle>{role}</ResourceCardSubtitle>
      </ResourceCardHeading>
    </ResourceCardHeader>
  )
}
