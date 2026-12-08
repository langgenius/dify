import { Badge } from '@langgenius/dify-ui/badge'
import { useTranslation } from 'react-i18next'

export function ExternalAgentBadge() {
  const { t } = useTranslation(['agentRoster'])
  return <Badge>{t(($) => $['roster.nodeSelector.source.external'])}</Badge>
}
