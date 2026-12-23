'use client'

import type { AccountMcpConnectionResponse } from '@dify/contracts/api/console/account/types.gen'
import { zGrantScope } from '@dify/contracts/api/console/mcp/zod.gen'
import { Alert, AlertDescription } from '@langgenius/dify-ui/alert'
import { AlertDialogTrigger, createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useQuery } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import { AccountTable, AccountTableStatus } from '../account-table'
import TokenTime from '../personal-access-tokens/token-time'
import DisconnectAgent from './disconnect-agent'

/** The agents signed in to the openapi MCP server as this account, each one disconnectable. */
export default function McpConnections() {
  const { t } = useTranslation(['accountSettings', 'knowledgeSpace'])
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
        <h3 id={headingId} className="system-xs-semibold text-text-primary">
          {t(($) => $['mcpServer.agentsTitle'])}
        </h3>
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
        <Alert type="warning" className="mt-2.5">
          <AlertDescription>
            {t(($) => $['mcpServer.agentsFull'], { limit: query.data?.limit })}
          </AlertDescription>
        </Alert>
      )}
      <div className="mt-2.5">
        <AccountTableStatus
          query={query}
          errorMessage={loadErrorMessage}
          emptyMessage={query.data && count === 0 ? t(($) => $['mcpServer.noAgents']) : undefined}
        />
        {(query.isPending || count > 0) && (
          <AccountTable
            caption={t(($) => $['mcpServer.agentsTitle'])}
            minWidthClassName="min-w-160"
            busy={query.isPending}
            columns={
              <>
                <th className="px-3">{t(($) => $['mcpServer.agent'])}</th>
                <th className="w-44 px-3">{t(($) => $['mcpServer.workspace'])}</th>
                <th className="w-26 px-3">{t(($) => $['personalAccessToken.lastUsed'])}</th>
                <th className="w-30 px-3">{t(($) => $['mcpServer.endsIfUnused'])}</th>
                <th className="w-28 px-3">
                  <span className="sr-only">{t(($) => $['resourceAccessToken.actions'])}</span>
                </th>
              </>
            }
          >
            <tbody>
              {query.isPending && (
                <tr className="border-t border-divider-regular">
                  <td className="px-3 py-2.5">
                    <SkeletonText className="w-28 system-xs-medium" />
                    <SkeletonText className="w-40 system-xs-regular" />
                  </td>
                  <td className="px-3">
                    <SkeletonText className="w-24 system-xs-regular" />
                  </td>
                  <td className="px-3">
                    <SkeletonText className="w-14 system-xs-regular" />
                  </td>
                  <td className="px-3">
                    <SkeletonText className="w-16 system-xs-regular" />
                  </td>
                  <td className="px-3">
                    <Skeleton className="ms-auto h-6 w-20 rounded-md" />
                  </td>
                </tr>
              )}
              {query.data?.data.map((connection) => (
                <tr key={connection.id} className="border-t border-divider-regular">
                  <td className="px-3 py-2.5">
                    <div className="truncate system-xs-medium text-text-primary">
                      {connection.name}
                    </div>
                    <div className="text-text-tertiary">
                      {connection.scopes.includes(zGrantScope.enum['openapi:write'])
                        ? t(($) => $['agents.scopeOpenapiWrite'], { ns: 'knowledgeSpace' })
                        : t(($) => $['agents.scopeOpenapiRead'], { ns: 'knowledgeSpace' })}
                    </div>
                  </td>
                  <td className="truncate px-3">
                    {connection.workspace_id === null
                      ? t(($) => $['personalAccessToken.allWorkspaces'])
                      : (workspaceNames.get(connection.workspace_id) ?? connection.workspace_id)}
                  </td>
                  <td className="px-3 text-text-tertiary">
                    <TokenTime value={connection.last_used_at ?? null} />
                  </td>
                  <td className="px-3">
                    <TokenTime value={connection.expires_at} expiration />
                  </td>
                  <td className="px-3 text-end">
                    <AlertDialogTrigger
                      handle={disconnectHandle}
                      payload={connection}
                      render={
                        <Button
                          size="sm"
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
          </AccountTable>
        )}
      </div>
      <DisconnectAgent handle={disconnectHandle} />
    </section>
  )
}
