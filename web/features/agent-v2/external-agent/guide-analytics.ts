import type { CloudPlan } from '@dify/contracts/api/console/workspaces/types.gen'
import { useAtomValue } from 'jotai'
import { useRef } from 'react'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { currentWorkspaceAtom } from '@/context/workspace-state'

export type ExternalAgentGuideEntryPoint = 'notification' | 'empty_state' | 'header'
export type ExternalAgentGuideStep = 1 | 2 | 3
export type ExternalAgentGuideCta = 'connect' | 'templates' | 'quick_start' | 'dismiss'

type GuideAction =
  | { action: 'opened'; entry_point: ExternalAgentGuideEntryPoint }
  | { action: 'step_viewed' | 'skipped'; step: ExternalAgentGuideStep }
  | { action: 'sandbox_popover_opened' | 'sandbox_url_copied' | 'completed' }
  | { action: 'cta_clicked'; cta: ExternalAgentGuideCta }

type GuideSession = {
  workspaceId: string
  workspacePlan: CloudPlan
  step: ExternalAgentGuideStep
}

export const EXTERNAL_AGENT_GUIDE_LAST_STEP = 3

export function useExternalAgentGuideAnalytics() {
  const { id, plan } = useAtomValue(currentWorkspaceAtom)
  const sessionRef = useRef<GuideSession>(null)

  function track(session: GuideSession, event: GuideAction) {
    trackEvent('external_agent_guide', {
      workspace_id: session.workspaceId,
      workspace_plan: session.workspacePlan,
      ...event,
    })
  }

  function withSession(event: GuideAction) {
    if (sessionRef.current) track(sessionRef.current, event)
  }

  function trackOpened(entryPoint: ExternalAgentGuideEntryPoint) {
    if (!id || !plan || sessionRef.current) return
    const session: GuideSession = { workspaceId: id, workspacePlan: plan, step: 1 }
    sessionRef.current = session
    track(session, { action: 'opened', entry_point: entryPoint })
    track(session, { action: 'step_viewed', step: 1 })
  }

  function trackStep(step: ExternalAgentGuideStep) {
    const session = sessionRef.current
    if (!session) return
    session.step = step
    track(session, { action: 'step_viewed', step })
  }

  function trackClosed() {
    const session = sessionRef.current
    if (!session) return
    sessionRef.current = null
    track(
      session,
      session.step === EXTERNAL_AGENT_GUIDE_LAST_STEP
        ? { action: 'completed' }
        : { action: 'skipped', step: session.step },
    )
  }

  return {
    trackOpened,
    trackStep,
    trackClosed,
    trackSandboxOpened: () => withSession({ action: 'sandbox_popover_opened' }),
    trackSandboxCopied: () => withSession({ action: 'sandbox_url_copied' }),
    trackCta: (cta: ExternalAgentGuideCta) => withSession({ action: 'cta_clicked', cta }),
  }
}

export type ExternalAgentGuideAnalytics = ReturnType<typeof useExternalAgentGuideAnalytics>
