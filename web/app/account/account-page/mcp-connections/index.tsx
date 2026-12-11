'use client'

import type { AccountMcpConnectionResponse } from '@dify/contracts/api/console/account/types.gen'
import { zGrantScope } from '@dify/contracts/api/console/mcp/zod.gen'
import { Alert, AlertDescription } from '@langgenius/dify-ui/alert'
import { AlertDialogTrigger, createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { useQuery } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import TokenTime from '../personal-access-tokens/token-time'
import DisconnectAgent from './disconnect-agent'

/** The agents signed in to the openapi MCP server as this account, each one disconnectable. */
export default function McpConnections() {
  const { t } = useTranslation(['accountSettings', 'knowledgeSpace', 'common'])
  const headingId = useId()
  const [disconnectHandle] = useState(() => createAlertDialogHandle<AccountMcpConnectionResponse>())
  const query = useQuery(
    consoleQuery.account.mcpServer.connections.get.queryOptions({ meta: { errorToast: false } }),
  )
  const workspaces = useQuery(
    consoleQuery.workspaces.get.queryOptions({ meta: { errorToast: false } }),
  )
  const loadErrorMessage = useRequestErrorMessage(
    query.error,
    t(($) => $['mcpServer.agentsLoadError']),
  )
  const workspaceNames = new Map(
    (workspaces.data?.workspaces ?? []).map((workspace) => [workspace.id, workspace.name]),
  )
  const count = query.data?.data.length ?? 0
  const full = query.data !== undefined && count >= query.data.limit

  return (
    <section className="mt-6" aria-labelledby={headingId}>
      <div className="flex items-baseline justify-between gap-3">
        <div>
          <h3 id={headingId} className="system-sm-semibold text-text-secondary">
            {t(($) => $['mcpServer.agentsTitle'])}
          </h3>
          <p className="mt-1 body-xs-regular text-text-tertiary">
            {t(($) => $['mcpServer.agentsDescription'])}
          </p>
        </div>
        {query.data && (
          <span
            className={
              full ? 'system-xs-medium text-text-warning' : 'system-xs-medium text-text-tertiary'
            }
          >
            {t(($) => $['mcpServer.agentsCount'], { used: count, limit: query.data.limit })}
          </span>
        )}
      </div>
      {full && (
        <Alert type="warning" className="mt-3">
          <AlertDescription>
            {t(($) => $['mcpServer.agentsFull'], { limit: query.data?.limit })}
          </AlertDescription>
        </Alert>
      )}
      <div className="mt-3">
        {query.isPending && (
          <div className="h-18 animate-pulse rounded-lg bg-background-section" aria-busy="true" />
        )}
        {query.isError && (
          <div role="alert" className="flex flex-wrap items-center justify-center gap-2 py-4">
            {loadErrorMessage}
            <Button onClick={() => void query.refetch()}>
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          </div>
        )}
        {query.data &&
          (count === 0 ? (
            <div className="flex h-18 items-center justify-center rounded-lg bg-background-section system-sm-medium text-text-primary">
              {t(($) => $['mcpServer.noAgents'])}
            </div>
          ) : (
            <table className="w-full table-fixed system-xs-regular text-text-secondary">
              <caption className="sr-only">{t(($) => $['mcpServer.agentsTitle'])}</caption>
              <thead className="h-8 text-start system-xs-medium text-text-tertiary">
                <tr>
                  <th className="pe-2 text-start">{t(($) => $['mcpServer.agent'])}</th>
                  <th className="w-34 px-2 text-start">{t(($) => $['mcpServer.workspace'])}</th>
                  <th className="w-24 px-2 text-start">
                    {t(($) => $['personalAccessToken.lastUsed'])}
                  </th>
                  <th className="w-28 px-2 text-start">{t(($) => $['mcpServer.endsIfUnused'])}</th>
                  <th className="w-24 ps-2">
                    <span className="sr-only">{t(($) => $['resourceAccessToken.actions'])}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {query.data.data.map((connection) => (
                  <tr key={connection.id} className="border-t border-divider-subtle">
                    <td className="py-2.5 pe-2">
                      <div className="truncate system-xs-medium text-text-primary">
                        {connection.name}
                      </div>
                      <div className="text-text-tertiary">
                        {connection.scopes.includes(zGrantScope.enum['openapi:write'])
                          ? t(($) => $['agents.scopeOpenapiWrite'], { ns: 'knowledgeSpace' })
                          : t(($) => $['agents.scopeOpenapiRead'], { ns: 'knowledgeSpace' })}
                      </div>
                    </td>
                    <td className="truncate px-2">
                      {connection.workspace_id === null
                        ? t(($) => $['personalAccessToken.allWorkspaces'])
                        : (workspaceNames.get(connection.workspace_id) ?? connection.workspace_id)}
                    </td>
                    <td className="px-2 text-text-tertiary">
                      <TokenTime value={connection.last_used_at ?? null} />
                    </td>
                    <td className="px-2">
                      <TokenTime value={connection.expires_at} expiration />
                    </td>
                    <td className="ps-2 text-end">
                      <AlertDialogTrigger
                        handle={disconnectHandle}
                        payload={connection}
                        render={
                          <Button
                            size="small"
                            tone="destructive"
                            aria-label={t(($) => $['mcpServer.disconnectLabel'], {
                              name: connection.name,
                            })}
                          />
                        }
                      >
                        {t(($) => $['mcpServer.disconnect'])}
                      </AlertDialogTrigger>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ))}
      </div>
      <DisconnectAgent handle={disconnectHandle} />
    </section>
  )
}
