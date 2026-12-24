import { cn } from '@langgenius/dify-ui/cn'

/** The icons these areas have in the main navigation and in settings. */
const GROUP_ICONS: Readonly<Record<string, string>> = {
  agent: 'i-custom-vender-main-nav-agent',
  app: 'i-custom-vender-main-nav-studio-v2',
  billing: 'i-ri-money-dollar-circle-line',
  credential: 'i-ri-key-2-line',
  dataset: 'i-custom-vender-main-nav-knowledge-v2',
  integration: 'i-custom-vender-main-nav-integrations-v2',
  skill: 'i-custom-vender-main-nav-skill',
  workspace: 'i-ri-building-line',
}

export function GroupIcon({ groupKey, className }: { groupKey: string; className?: string }) {
  return (
    <span
      aria-hidden
      className={cn(
        'size-4 shrink-0 text-text-tertiary',
        GROUP_ICONS[groupKey] ?? 'i-ri-shield-user-line',
        className,
      )}
    />
  )
}
