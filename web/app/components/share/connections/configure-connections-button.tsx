'use client'

import type { ButtonProps } from '@langgenius/dify-ui/button'
import type { RequiredConnectionService } from './required-services'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'
import { getServiceConnectionStatus } from './connection-status'

type Props = Omit<ButtonProps, 'children' | 'variant'> & {
  services?: readonly RequiredConnectionService[]
  warningCount?: number
}

const EMPTY_SERVICES: readonly RequiredConnectionService[] = []

export default function ConfigureConnectionsButton({
  services = EMPTY_SERVICES,
  warningCount,
  ...props
}: Props) {
  const { t } = useTranslation(['share'])
  const count =
    warningCount ??
    services.filter((service) => {
      const selectedConnection = service.availableConnections.find(
        (connection) => connection.id === service.selectedConnectionId,
      )
      const status = getServiceConnectionStatus(service, selectedConnection)
      return status !== 'connected'
    }).length

  return (
    <Button variant="ghost" {...props}>
      <span className="i-ri-link size-4" aria-hidden="true" />
      {t(($) => $['connections.configure.title'], { ns: 'share' })}
      {count > 0 && (
        <Badge size="xs" tone="warning">
          {count}
        </Badge>
      )}
    </Button>
  )
}
