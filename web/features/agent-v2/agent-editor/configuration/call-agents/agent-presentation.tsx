import type { CallTargetIdentity } from '@dify/contracts/api/console/agent/types.gen'
import type { AppIconProps } from '@/app/components/base/app-icon'
import { Badge } from '@langgenius/dify-ui/badge'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'

export function CallAgentAvatar({
  kind,
  icon,
  compact = false,
}: {
  kind: CallTargetIdentity['kind']
  icon: AppIconProps['icon']
  compact?: boolean
}) {
  return (
    <AppIcon
      icon={icon}
      shape="circle"
      size="small"
      className={compact ? 'size-5 shrink-0 text-sm' : 'shrink-0'}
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
