import { useAtomValue } from 'jotai'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { currentWorkspaceAtom } from '@/context/workspace-state'

export type ExternalAgentGuideEntryPoint = 'notification' | 'empty_state' | 'header'

type GuideEvent =
  | { action: 'opened'; entry_point: ExternalAgentGuideEntryPoint }
  | { action: 'step_viewed' | 'skipped'; step: number }
  | { action: 'sandbox_popover_opened' | 'sandbox_url_copied' | 'completed' }
  | { action: 'cta_clicked'; cta: 'connect' | 'templates' | 'dismiss' }

export function useExternalAgentGuideTracking() {
  const { id, plan } = useAtomValue(currentWorkspaceAtom)

  return (event: GuideEvent) => {
    if (!id || !plan) return
    trackEvent('external_agent_guide', { workspace_id: id, workspace_plan: plan, ...event })
  }
}
