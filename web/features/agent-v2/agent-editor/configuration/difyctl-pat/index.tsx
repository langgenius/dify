'use client'

import type { AgentDifyctlPatResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { BadgeTone } from '@langgenius/dify-ui/badge'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { skipToken, useMutation, useQuery } from '@tanstack/react-query'
import { useCallback, useId } from 'react'
import { useTranslation } from 'react-i18next'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'
import { isNotFoundError } from '@/service/http-error'
import { ConfigureSection } from '../common/section'
import { useAgentConfigApiContext } from '../config-context'
import { useAgentOrchestrateReadOnly } from '../read-only-context'

const PERSONAL_ACCESS_TOKENS_HREF = '/account#personal-access-tokens-heading'

type DifyctlPatStatus = NonNullable<AgentDifyctlPatResponse['status']>

const STATUS_BADGE_TONE: Record<DifyctlPatStatus, BadgeTone> = {
  active: 'success',
  access_issue: 'warning',
  revoked: 'destructive',
}

export function AgentDifyctlPatCard() {
  const { t } = useTranslation(['agentV2'])
  const { agentId } = useAgentConfigApiContext()
  const readOnly = useAgentOrchestrateReadOnly()
  const { formatTimeFromNow } = useFormatTimeFromNow()
  const labelId = useId()

  const patQuery = useQuery(
    consoleQuery.agent.byAgentId.difyctlPat.get.queryOptions({
      input: agentId ? { params: { agent_id: agentId } } : skipToken,
      meta: { errorToast: false },
    }),
  )

  const { mutate: issuePat, isPending: isIssuing } = useMutation(
    consoleQuery.agent.byAgentId.difyctlPat.post.mutationOptions(),
  )
  const { mutate: disablePat, isPending: isDisabling } = useMutation(
    consoleQuery.agent.byAgentId.difyctlPat.delete.mutationOptions(),
  )

  const isMutating = isIssuing || isDisabling

  const handleIssue = useCallback(() => {
    if (!agentId) return
    issuePat({ params: { agent_id: agentId } })
  }, [agentId, issuePat])

  const handleDisable = useCallback(() => {
    if (!agentId) return
    disablePat({ params: { agent_id: agentId } })
  }, [agentId, disablePat])

  if (!agentId) return null
  if (patQuery.isError && isNotFoundError(patQuery.error)) return null
  if (!patQuery.data) return null

  const data = patQuery.data
  const status: DifyctlPatStatus = data.status ?? 'revoked'
  const statusLabel =
    status === 'active'
      ? t(($) => $['agentDetail.configure.difyctl.status.active'])
      : status === 'access_issue'
        ? t(($) => $['agentDetail.configure.difyctl.status.accessIssue'])
        : t(($) => $['agentDetail.configure.difyctl.status.revoked'])

  const issuerName =
    data.issuer_name ?? t(($) => $['agentDetail.configure.difyctl.fields.unknownIssuer'])

  const parsedLastUsed = data.last_used_at ? Date.parse(data.last_used_at) : Number.NaN
  const lastUsedText = Number.isFinite(parsedLastUsed)
    ? formatTimeFromNow(parsedLastUsed)
    : t(($) => $['agentDetail.configure.difyctl.fields.neverUsed'])

  const maskedSecret = data.secret_last_four ? `••••${data.secret_last_four}` : '••••'

  return (
    <ConfigureSection
      label={t(($) => $['agentDetail.configure.difyctl.title'])}
      labelId={labelId}
      actions={
        data.enabled ? (
          <Badge size="sm" tone={STATUS_BADGE_TONE[status]}>
            {statusLabel}
          </Badge>
        ) : undefined
      }
    >
      <div className="rounded-xl border border-components-panel-border bg-components-panel-on-panel-item-bg p-3">
        {!data.enabled ? (
          <div className="flex flex-col gap-3">
            <p className="system-xs-regular text-text-secondary">
              {t(($) => $['agentDetail.configure.difyctl.description'])}
            </p>
            {!readOnly && (
              <div className="flex items-center">
                <Button
                  type="button"
                  variant="secondary"
                  size="small"
                  loading={isIssuing}
                  disabled={isMutating}
                  onClick={handleIssue}
                >
                  {t(($) => $['agentDetail.configure.difyctl.actions.enable'])}
                </Button>
              </div>
            )}
          </div>
        ) : (
          <div className="flex flex-col gap-3">
            <dl className="grid grid-cols-1 gap-1.5 system-xs-regular sm:grid-cols-3">
              <div className="flex flex-col gap-0.5">
                <dt className="text-text-tertiary">
                  {t(($) => $['agentDetail.configure.difyctl.fields.issuer'])}
                </dt>
                <dd title={issuerName} className="truncate system-xs-medium text-text-primary">
                  {issuerName}
                </dd>
              </div>
              <div className="flex flex-col gap-0.5">
                <dt className="text-text-tertiary">
                  {t(($) => $['agentDetail.configure.difyctl.fields.token'])}
                </dt>
                <dd className="font-mono system-xs-medium text-text-primary">{maskedSecret}</dd>
              </div>
              <div className="flex flex-col gap-0.5">
                <dt className="text-text-tertiary">
                  {t(($) => $['agentDetail.configure.difyctl.fields.lastUsed'])}
                </dt>
                <dd
                  title={data.last_used_at ?? lastUsedText}
                  className="truncate system-xs-medium text-text-primary"
                >
                  {lastUsedText}
                </dd>
              </div>
            </dl>
            {!readOnly && (
              <div className="flex flex-wrap items-center gap-2">
                {data.is_owner === true && (
                  <Link
                    href={PERSONAL_ACCESS_TOKENS_HREF}
                    className={buttonVariants({ variant: 'secondary', size: 'small' })}
                  >
                    {t(($) => $['agentDetail.configure.difyctl.actions.editPermissions'])}
                  </Link>
                )}
                <Button
                  type="button"
                  variant="secondary"
                  size="small"
                  loading={isIssuing}
                  disabled={isMutating}
                  onClick={handleIssue}
                >
                  {t(($) => $['agentDetail.configure.difyctl.actions.reissue'])}
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  tone="destructive"
                  size="small"
                  loading={isDisabling}
                  disabled={isMutating}
                  onClick={handleDisable}
                >
                  {t(($) => $['agentDetail.configure.difyctl.actions.disable'])}
                </Button>
              </div>
            )}
          </div>
        )}
      </div>
    </ConfigureSection>
  )
}
