import type { CloudPlan } from '@dify/contracts/api/console/workspaces/types.gen'
import { useAtomValue } from 'jotai'
import { useRef } from 'react'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { currentWorkspaceAtom } from '@/context/workspace-state'

export type ExternalAgentVerificationAction = 'verify_failed' | 'verify_succeeded'

type ConnectionAction =
  | { action: 'opened' | ExternalAgentVerificationAction }
  | { action: 'saved'; external_agent_id: string }
  | { action: 'abandoned'; has_verified: boolean }

type ConnectionMode = 'create' | 'edit'
type ConnectionSession = {
  workspaceId: string
  workspacePlan: CloudPlan
  hasVerified: boolean
}

export function useExternalAgentConnectionAnalytics(mode: ConnectionMode) {
  const { id, plan } = useAtomValue(currentWorkspaceAtom)
  const sessionRef = useRef<ConnectionSession>(null)

  function track(context: ConnectionSession, event: ConnectionAction) {
    trackEvent('external_agent_connect', {
      workspace_id: context.workspaceId,
      workspace_plan: context.workspacePlan,
      mode,
      ...event,
    })
  }

  function trackOpenChange(open: boolean, hasVerified = false) {
    if (open) {
      if (!id || !plan || sessionRef.current) return
      const context = { workspaceId: id, workspacePlan: plan, hasVerified }
      sessionRef.current = context
      track(context, { action: 'opened' })
    } else if (sessionRef.current) {
      const context = sessionRef.current
      sessionRef.current = null
      track(context, { action: 'abandoned', has_verified: context.hasVerified })
    }
  }

  function trackVerification(action: ExternalAgentVerificationAction) {
    const context = sessionRef.current
    if (!context) return
    if (action === 'verify_succeeded') context.hasVerified = true
    track(context, { action })
  }

  function trackSaved(agentId: string) {
    const context = sessionRef.current
    if (!context) return
    sessionRef.current = null
    track(context, { action: 'saved', external_agent_id: agentId })
  }

  return { trackOpenChange, trackVerification, trackSaved }
}
