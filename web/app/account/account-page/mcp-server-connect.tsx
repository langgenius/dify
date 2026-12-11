'use client'

import { useQuery } from '@tanstack/react-query'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { DIFY_MCP_SERVER } from '@/features/mcp-connect/agents'
import { ConnectAgent, TokenSnippets } from '@/features/mcp-connect/connect-agent'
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
        <div className="rounded-lg border border-divider-regular bg-components-panel-bg p-4">
          <ConnectAgent mcpUrl={data.mcp_url} server={DIFY_MCP_SERVER} />
          <details className="mt-4 border-t border-divider-subtle pt-3">
            <summary className="cursor-pointer system-sm-medium text-text-primary">
              {t(($) => $['mcpServer.tokenTitle'])}
            </summary>
            <div className="flex flex-col gap-2.5 pt-3">
              <p className="system-xs-regular text-text-tertiary">
                {t(($) => $['mcpServer.tokenHint'])}
              </p>
              <TokenSnippets mcpUrl={data.mcp_url} server={DIFY_MCP_SERVER} />
            </div>
          </details>
        </div>
      </section>
      <div className="mb-6 border border-divider-subtle" />
    </>
  )
}
