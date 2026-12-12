'use client'

import { Alert, AlertDescription, AlertTitle } from '@langgenius/dify-ui/alert'
import { Badge } from '@langgenius/dify-ui/badge'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useQuery } from '@tanstack/react-query'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { DIFY_MCP_SERVER } from '@/features/mcp-connect/agents'
import { ConnectAgentCard } from '@/features/mcp-connect/connect-agent-card'
import { consoleQuery } from '@/service/console'
import McpConnections from './mcp-connections'

/** How to connect an agent to the openapi MCP server, or that it is off on this deployment. */
export default function McpServerConnect() {
  const { t } = useTranslation(['accountSettings'])
  const headingId = useId()
  const { data } = useQuery(
    consoleQuery.account.mcpServer.get.queryOptions({ meta: { errorToast: false } }),
  )
  if (!data) return null
  const enabled = data.mcp_enabled

  return (
    <>
      <section className="mb-8" aria-labelledby={headingId}>
        <div className="flex items-center justify-between gap-3">
          <h2 id={headingId} className="system-sm-semibold text-text-secondary">
            {t(($) => $['mcpServer.title'])}
          </h2>
          <Badge size="md" tone={enabled ? 'success' : 'neutral'}>
            <StatusDot size="small" status={enabled ? 'success' : 'disabled'} />
            {enabled ? t(($) => $['mcpServer.statusOn']) : t(($) => $['mcpServer.statusOff'])}
          </Badge>
        </div>
        <p className="mt-1 mb-5 body-xs-regular text-text-tertiary">
          {t(($) => $['mcpServer.description'])}
        </p>
        <h3 className="mb-2.5 system-xs-semibold text-text-primary">
          {t(($) => $['mcpServer.connectTitle'])}
        </h3>
        {enabled ? (
          <ConnectAgentCard
            mcpUrl={data.mcp_url}
            server={DIFY_MCP_SERVER}
            tokenHint={t(($) => $['mcpServer.tokenHint'])}
          />
        ) : (
          <Alert type="info">
            <AlertTitle>{t(($) => $['mcpServer.offTitle'])}</AlertTitle>
            <AlertDescription>{t(($) => $['mcpServer.offDescription'])}</AlertDescription>
          </Alert>
        )}
        <McpConnections />
      </section>
      <div className="mb-6 border border-divider-subtle" />
    </>
  )
}
