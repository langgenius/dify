'use client'

import { useQuery } from '@tanstack/react-query'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { DIFY_MCP_SERVER } from '@/features/mcp-connect/agents'
import { ConnectAgentCard } from '@/features/mcp-connect/connect-agent-card'
import { consoleQuery } from '@/service/console'

/** How to connect an agent to the openapi MCP server; nothing while this deployment doesn't offer it. */
export default function McpServerConnect() {
  const { t } = useTranslation(['accountSettings'])
  const headingId = useId()
  const { data } = useQuery(
    consoleQuery.account.mcpServer.get.queryOptions({ meta: { errorToast: false } }),
  )
  if (!data?.available) return null

  return (
    <>
      <section className="mb-8" aria-labelledby={headingId}>
        <h2 id={headingId} className="system-sm-semibold text-text-secondary">
          {t(($) => $['mcpServer.title'])}
        </h2>
        <p className="mt-1 mb-4 body-xs-regular text-text-tertiary">
          {t(($) => $['mcpServer.description'])}
        </p>
        <ConnectAgentCard
          mcpUrl={data.mcp_url}
          server={DIFY_MCP_SERVER}
          tokenHint={t(($) => $['mcpServer.tokenHint'])}
        />
      </section>
      <div className="mb-6 border border-divider-subtle" />
    </>
  )
}
