import type { PersonalAccessTokenResponse } from '@dify/contracts/api/console/account/types.gen'
import { Button } from '@langgenius/dify-ui/button'
import { DialogClose, DialogDescription, DialogTitle } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import WorkspaceRole from './workspace-role'

const MAX_SKELETON_ROWS = 6

export default function ScopeDetails({
  token: listedToken,
}: {
  token: PersonalAccessTokenResponse
}) {
  const { t } = useTranslation(['accountSettings', 'common', 'dataset', 'navigation'])
  const [now] = useState(Date.now)
  const query = useQuery(
    consoleQuery.account.personalAccessTokens.byTokenId.get.queryOptions({
      meta: { errorToast: false },
      input: { params: { token_id: listedToken.id } },
    }),
  )
  const loadErrorMessage = useRequestErrorMessage(
    query.error,
    t(($) => $['resourceAccessToken.loadError']),
  )
  const detail = query.data
  const token = detail?.token ?? listedToken
  const expiresAt = token.expires_at ? new Date(token.expires_at) : null
  const hasExpired = expiresAt !== null && expiresAt.getTime() < now
  const expiration = hasExpired ? expiresAt.toISOString().slice(0, 10) : null
  const unavailableResourceCount =
    detail?.resources.filter(
      (resource) => !resource.available && resource.reason !== 'workspace_not_current',
    ).length ?? 0
  const unavailableWorkspaceCount =
    detail?.workspaces.filter((workspace) => !workspace.available).length ?? 0
  const unavailableCount = unavailableResourceCount + unavailableWorkspaceCount
  const disabledWorkspaceStatus = t(
    ($) => $['workspaceUnavailable.planLimitDescriptionWithoutName'],
    {
      ns: 'navigation',
    },
  )
  return (
    <>
      <div className="ps-6 pe-14 pt-6 pb-2">
        <DialogTitle>{t(($) => $['personalAccessToken.scopeTitle'])}</DialogTitle>
        <div className="mt-1">
          <DialogDescription>
            {t(($) => $['personalAccessToken.effectiveAccess'])}
          </DialogDescription>
        </div>
        <DialogClose
          render={
            <IconButton
              aria-label={t(($) => $['operation.close'], { ns: 'common' })}
              className="absolute inset-e-5 top-5"
            >
              <span aria-hidden="true" className="i-ri-close-line size-4" />
            </IconButton>
          }
        />
      </div>
      {query.isError && (
        <div role="alert" className="p-6">
          {loadErrorMessage}
          <Button onClick={() => query.refetch()}>
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </Button>
        </div>
      )}
      {(detail || query.isPending) && (
        <>
          <div className="px-6 pt-2.5 pb-5 system-xs-regular text-text-tertiary">
            <div className="flex flex-wrap items-baseline gap-1.5">
              <span>{t(($) => $['resourceAccessToken.token'])}:</span>
              <span className="min-w-0 flex-1 system-sm-medium break-words text-text-secondary">
                {token.name}
              </span>
              <span>
                {t(($) => $['resourceAccessToken.createdColumn'])} ·{' '}
                {new Date(token.created_at).toISOString().slice(0, 10)}
              </span>
            </div>
            {expiration && (
              <p className="mt-1 text-text-destructive">
                {t(($) => $['personalAccessToken.expiredDate'], { date: expiration })}
              </p>
            )}
            {!detail && token.unavailable_count > 0 && (
              <SkeletonText className="mt-1 w-60 system-xs-regular" />
            )}
            {unavailableCount > 0 && (
              <p className="mt-1 text-text-warning">
                {unavailableResourceCount > 0 && unavailableWorkspaceCount > 0
                  ? t(($) => $['personalAccessToken.unavailableResourcesAndWorkspaces'], {
                      count: unavailableCount,
                    })
                  : unavailableResourceCount > 0
                    ? t(($) => $['personalAccessToken.unavailableResources'], {
                        count: unavailableCount,
                      })
                    : t(($) => $['personalAccessToken.unavailableWorkspaces'], {
                        count: unavailableCount,
                      })}
              </p>
            )}
          </div>
          <div className="flex max-h-115 flex-col gap-6 overflow-y-auto px-6">
            <section aria-labelledby="pat-resource-scope" aria-busy={!detail}>
              <h3 id="pat-resource-scope" className="mb-3 system-sm-semibold text-text-secondary">
                {t(($) => $['resourceAccessToken.resources'])}
              </h3>
              {token.resource_scope_mode === 'selected' ? (
                <div className="overflow-hidden rounded-lg border border-components-panel-border">
                  <table className="w-full table-fixed system-xs-regular text-text-secondary">
                    <thead className="bg-background-section text-text-tertiary">
                      <tr>
                        <th className="w-2/5 px-3 py-2">
                          {t(($) => $['resourceAccessToken.resources'])}
                        </th>
                        <th className="w-1/3 px-3 py-2">
                          {t(($) => $['personalAccessToken.workspace'])}
                        </th>
                        <th className="px-3 py-2">{t(($) => $['personalAccessToken.status'])}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {!detail &&
                        Array.from(
                          { length: Math.min(token.resource_count, MAX_SKELETON_ROWS) },
                          (_, index) => (
                            <tr key={index} className="border-t border-components-panel-border">
                              <td className="p-3">
                                <SkeletonText className="w-28 system-sm-medium" />
                                <SkeletonText className="mt-0.5 system-xs-regular" />
                                <SkeletonText className="w-32 system-xs-regular" />
                              </td>
                              <td className="p-3">
                                <SkeletonText className="w-24 system-xs-regular" />
                              </td>
                              <td className="p-3">
                                <SkeletonText className="w-14 system-xs-regular" />
                              </td>
                            </tr>
                          ),
                        )}
                      {detail?.resources.map((resource) => {
                        const resourceType =
                          resource.resource_type === 'app'
                            ? t(($) => $['resourceAccessToken.tabApps'])
                            : resource.resource_type === 'dataset'
                              ? t(($) => $['resourceAccessToken.tabKnowledgeBases'])
                              : t(($) => $['personalAccessToken.appDeployment'])
                        const deployments =
                          resource.resource_type === 'app'
                            ? [
                                t(($) => $['metadata.datasetMetadata.builtIn'], {
                                  ns: 'dataset',
                                }),
                              ]
                            : resource.resource_type === 'app_deployment'
                              ? [resource.display_name.split(' / ').at(-1)]
                              : []
                        return (
                          <tr
                            key={`${resource.resource_type}:${resource.resource_id}`}
                            className="border-t border-components-panel-border"
                          >
                            <td className="p-3 break-words">
                              <div className="system-sm-medium">{resource.display_name}</div>
                              <div className="mt-0.5 system-xs-regular text-text-tertiary">
                                {resourceType} · ID: {resource.resource_id}
                              </div>
                            </td>
                            <td className="p-3 break-words">
                              {resource.workspace_name.replace(/'s Workspace$/, '')}
                              {deployments.length > 0 ? (
                                <>
                                  {' · '}
                                  {deployments.join(', ')}
                                </>
                              ) : null}
                            </td>
                            <td className={resource.available ? 'p-3' : 'p-3 text-text-warning'}>
                              {resource.available
                                ? t(($) => $['personalAccessToken.allowed'])
                                : resource.reason === 'workspace_not_current'
                                  ? t(($) => $['personalAccessToken.workspaceNotCurrent'])
                                  : resource.reason === 'workspace_member_disabled'
                                    ? disabledWorkspaceStatus
                                    : t(($) => $['personalAccessToken.deleted'])}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="system-xs-regular text-text-tertiary">
                  {token.resource_scope_mode === 'all'
                    ? t(($) => $['personalAccessToken.allIncludingFuture'])
                    : t(($) => $['personalAccessToken.noResourceCalls'])}
                </p>
              )}
            </section>
            <section aria-labelledby="pat-workspace-scope" aria-busy={!detail}>
              <h3 id="pat-workspace-scope" className="mb-3 system-sm-semibold text-text-secondary">
                {t(($) => $['personalAccessToken.manageWorkspaces'])}
              </h3>
              {token.workspace_scope_mode === 'selected' ? (
                <div className="overflow-hidden rounded-lg border border-components-panel-border">
                  <table className="w-full table-fixed system-xs-regular text-text-secondary">
                    <thead className="bg-background-section text-text-tertiary">
                      <tr>
                        <th className="w-2/5 px-3 py-2">
                          {t(($) => $['personalAccessToken.workspace'])}
                        </th>
                        <th className="w-1/3 px-3 py-2">
                          {t(($) => $['personalAccessToken.yourRole'])}
                        </th>
                        <th className="px-3 py-2">{t(($) => $['personalAccessToken.status'])}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {!detail &&
                        Array.from(
                          { length: Math.min(token.workspace_count, MAX_SKELETON_ROWS) },
                          (_, index) => (
                            <tr key={index} className="border-t border-components-panel-border">
                              <td className="p-3">
                                <SkeletonText className="w-28 system-sm-medium" />
                              </td>
                              <td className="p-3">
                                <SkeletonText className="w-16 system-xs-regular" />
                              </td>
                              <td className="p-3">
                                <SkeletonText className="w-14 system-xs-regular" />
                              </td>
                            </tr>
                          ),
                        )}
                      {detail?.workspaces.map((workspace) => (
                        <tr
                          key={workspace.workspace_id}
                          className="border-t border-components-panel-border"
                        >
                          <td className="p-3 system-sm-medium break-words">
                            {workspace.display_name}
                          </td>
                          <td className="p-3 text-text-tertiary">
                            <WorkspaceRole role={workspace.role} />
                          </td>
                          <td className={workspace.available ? 'p-3' : 'p-3 text-text-warning'}>
                            {workspace.available
                              ? t(($) => $['personalAccessToken.allowed'])
                              : workspace.reason === 'workspace_member_disabled'
                                ? disabledWorkspaceStatus
                                : t(($) => $['personalAccessToken.notMember'])}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="system-xs-regular text-text-tertiary">
                  {token.workspace_scope_mode === 'all'
                    ? t(($) => $['personalAccessToken.allIncludingFuture'])
                    : t(($) => $['personalAccessToken.noWorkspaceOperations'])}
                </p>
              )}
            </section>
          </div>
        </>
      )}
      <div className="flex justify-end px-6 py-4">
        <DialogClose render={<Button />}>
          {t(($) => $['operation.close'], { ns: 'common' })}
        </DialogClose>
      </div>
    </>
  )
}
