import { useTranslation } from 'react-i18next'
import { AgentRosterPlaceholderState } from './agent-roster-placeholder-state'

export function ExternalAgentEmptyState({ onClearFilters }: { onClearFilters?: () => void }) {
  const { t } = useTranslation(['agentRoster'])

  return (
    <div className="h-full overflow-y-auto px-2 pt-2 pb-8 sm:px-8">
      <AgentRosterPlaceholderState
        role="status"
        title={onClearFilters ? t(($) => $['roster.emptySearch']) : t(($) => $['external.empty'])}
        description={onClearFilters ? t(($) => $['roster.emptySearchDescription']) : undefined}
        action={
          onClearFilters
            ? { label: t(($) => $['roster.clearFilters']), onClick: onClearFilters }
            : undefined
        }
      />
    </div>
  )
}
