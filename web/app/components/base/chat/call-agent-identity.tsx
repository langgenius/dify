import type { TargetKind } from '@dify/contracts/api/console/agent/types.gen'
import type { AppIconProps } from '@/app/components/base/app-icon'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'

export function CallAgentAvatar({
  kind,
  icon,
  size = 'small',
  className,
}: {
  kind: TargetKind
  icon: AppIconProps['icon']
  size?: AppIconProps['size']
  className?: string
}) {
  return (
    <AppIcon
      icon={icon}
      shape="circle"
      size={size}
      className={cn('shrink-0', className)}
      fallback={
        kind === 'external'
          ? { content: '🔗', background: 'var(--color-components-icon-bg-midnight-soft)' }
          : { content: '🤖', background: 'var(--color-components-icon-bg-violet-soft)' }
      }
    />
  )
}

export function ExternalCallAgentBadge() {
  const { t } = useTranslation(['agentRoster'])

  return (
    <Badge>
      <span className="uppercase">{t(($) => $['roster.nodeSelector.source.external'])}</span>
    </Badge>
  )
}
