import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation, useNavigate } from 'react-router'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { getAgentDefaultSection, getAgentSectionAccess } from '@/features/agent-v2/acl'
import { useAgentPermissions } from '@/features/agent-v2/permissions'
import { AppPlanLockedDetails } from '@/features/subscription-downgrade/app-plan-locked-details'
import {
  getQuotaLockedConsoleResourceDetails,
  isQuotaLockedConsoleResource,
} from '@/features/subscription-downgrade/locked-resource-error'
import useDocumentTitle from '@/hooks/use-document-title'
import { isNotFoundError } from '@/service/http-error'

type AgentDetailLayoutProps = {
  agentId: string
  children: ReactNode
}

export function AgentDetailLayout({ agentId, children }: AgentDetailLayoutProps) {
  const { t } = useTranslation(['agentV2', 'agentRoster'])
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const { t: tCommon } = useTranslation(['common'])
  const { agentQuery, ...capabilities } = useAgentPermissions(agentId)
  const shouldRedirectToRoster = isNotFoundError(agentQuery.error)
  const section = pathname.endsWith('/access-config')
    ? 'access-config'
    : pathname.endsWith('/evaluation')
      ? 'evaluation'
      : pathname.endsWith('/access')
        ? 'access'
        : pathname.endsWith('/logs')
          ? 'logs'
          : pathname.endsWith('/monitoring')
            ? 'monitoring'
            : 'configure'
  const sectionTitle = t(($) => $[`agentDetail.sections.${section}`])
  const lockedResource = getQuotaLockedConsoleResourceDetails(
    agentQuery.error,
    'agent_disabled',
    agentId,
  )
  const agentTitle =
    lockedResource?.name ?? agentQuery.data?.name ?? t(($) => $['agentDetail.documentTitle'])
  const canAccessSection = getAgentSectionAccess(capabilities)[section]
  const defaultSection = getAgentDefaultSection(capabilities)
  const redirectPath = shouldRedirectToRoster
    ? '/agents'
    : agentQuery.isSuccess && !canAccessSection
      ? defaultSection
        ? `/agents/${agentId}/${defaultSection}`
        : '/agents'
      : undefined

  useDocumentTitle(`${sectionTitle} · ${agentTitle}`)

  useEffect(() => {
    if (redirectPath) void navigate(redirectPath, { replace: true })
  }, [navigate, redirectPath])

  if (agentQuery.isPending) return <LoadingPlaceholder className="h-full" />
  if (isQuotaLockedConsoleResource(agentQuery.error)) {
    return <AppPlanLockedDetails resource={lockedResource} returnToAgents />
  }
  if (redirectPath) return null
  if (agentQuery.isError) {
    return (
      <div role="alert" className="flex h-full items-center justify-center gap-3">
        <span>{t(($) => $['roster.loadingError'], { ns: 'agentRoster' })}</span>
        <Button onClick={() => void agentQuery.refetch()}>
          {tCommon(($) => $['operation.retry'])}
        </Button>
      </div>
    )
  }
  if (!canAccessSection) return null

  return (
    <div className="relative flex h-full min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
      <div className="min-h-0 min-w-0 flex-1 overflow-auto">{children}</div>
    </div>
  )
}
