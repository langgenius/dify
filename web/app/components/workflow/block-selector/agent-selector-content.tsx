import type { ReactNode } from 'react'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { Tabs, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

export type AgentSelectorSource = 'all' | 'dify' | 'external'

const sources: AgentSelectorSource[] = ['all', 'dify', 'external']

type AgentSelectorContentProps = {
  search: ReactNode
  source: AgentSelectorSource
  onSourceChange: (source: AgentSelectorSource) => void
  showSourceTabs: boolean
  children: ReactNode
  listClassName?: string
  activeTabClassName?: string
  externalTabBadge?: ReactNode
  afterList?: ReactNode
  action?: ReactNode
}

export function AgentSelectorContent({
  search,
  source,
  onSourceChange,
  showSourceTabs,
  children,
  listClassName,
  activeTabClassName = 'data-active:system-xs-semibold',
  externalTabBadge,
  afterList,
  action,
}: AgentSelectorContentProps) {
  const { t } = useTranslation(['agentRoster'])
  const externalBadgeId = useId()
  const listClass = cn(
    'flex max-h-64 min-h-26 flex-col overflow-y-auto overscroll-contain p-1',
    listClassName,
  )

  return (
    <>
      <div className="p-2">{search}</div>
      {showSourceTabs ? (
        <Tabs
          value={source}
          onValueChange={(value) => {
            if (value === 'all' || value === 'dify' || value === 'external') onSourceChange(value)
          }}
        >
          <TabsList
            aria-label={t(($) => $['roster.nodeSelector.dialogLabel'])}
            className="h-8 gap-0.5 border-b border-divider-subtle px-3"
          >
            {sources.map((tab) => {
              const hasBadge = tab === 'external' && externalTabBadge != null
              return (
                <TabsTab
                  key={tab}
                  value={tab}
                  aria-describedby={hasBadge ? externalBadgeId : undefined}
                  className={cn(
                    'h-6 gap-1 rounded-md border-0 px-2 py-1 system-xs-medium text-text-tertiary data-active:bg-state-base-hover-alt data-active:text-text-primary',
                    activeTabClassName,
                  )}
                >
                  {t(($) => $[`roster.nodeSelector.tabs.${tab}`])}
                  {hasBadge && (
                    <Badge id={externalBadgeId} aria-hidden size="xs">
                      {externalTabBadge}
                    </Badge>
                  )}
                </TabsTab>
              )
            })}
          </TabsList>
          {sources.map((tab) => (
            <TabsPanel key={tab} value={tab} className={listClass}>
              {children}
            </TabsPanel>
          ))}
        </Tabs>
      ) : (
        <div className={listClass}>{children}</div>
      )}
      {afterList}
      {action}
      <div className="flex h-8 items-center border-t border-divider-subtle px-4">
        <Link
          to={source === 'external' ? '/agents?agent_type=external' : '/agents'}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-0.5 rounded-sm system-xs-medium text-text-tertiary hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-state-accent-solid"
        >
          {t(($) => $['roster.nodeSelector.manageInAgentConsole'])}
          <span aria-hidden className="i-ri-arrow-right-up-line size-3" />
        </Link>
      </div>
    </>
  )
}
