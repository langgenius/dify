import type { MonitoringApps } from './data'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'

export function MonitoringAppsFilter({
  apps,
  value,
  onChange,
}: {
  apps: MonitoringApps
  value: string
  onChange: (value: string) => void
}) {
  const { t } = useTranslation(['agentRoster'])
  const items = [
    { value: 'all', label: t(($) => $['external.monitoring.allApps']), app: undefined },
    ...apps.flatMap((app) =>
      app.id && app.name
        ? [
            {
              value: app.id,
              label: app.name,
              app,
            },
          ]
        : [],
    ),
  ]

  return (
    <Select<string>
      items={items}
      value={value}
      onValueChange={(next) => {
        if (next) onChange(next)
      }}
    >
      <SelectTrigger aria-label={t(($) => $['external.monitoring.apps'])} className="w-35">
        <SelectValue />
        <SelectIcon />
      </SelectTrigger>
      <SelectContent className="w-65">
        {items.map((item) => (
          <SelectItem key={item.value} value={item.value} className="gap-2 system-md-regular">
            {item.app && (
              <AppIcon
                size="xs"
                icon={item.app}
                fallback={{ content: item.app.type === 'workflow' ? '🔄' : '💬' }}
              />
            )}
            <SelectItemText>{item.label}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
