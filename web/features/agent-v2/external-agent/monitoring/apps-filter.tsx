import type { MonitoringApps } from './data'
import { cn } from '@langgenius/dify-ui/cn'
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

const appTypeIcons: Record<string, string> = {
  workflow: 'i-ri-exchange-2-line',
  'advanced-chat': 'i-custom-vender-line-app-types-chatflow',
}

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
    { value: 'all', label: t(($) => $['external.monitoring.allApps']), icon: undefined },
    ...apps.flatMap((app) =>
      app.id && app.name
        ? [
            {
              value: app.id,
              label: app.name,
              icon: app.type && appTypeIcons[app.type],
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
            {item.icon && (
              <span aria-hidden className={cn('size-4 shrink-0 text-text-accent', item.icon)} />
            )}
            <SelectItemText>{item.label}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
