'use client'

import type { PersonalAccessTokenResponse } from '@dify/contracts/api/console/account/types.gen'
import type { SavedTokenFormPayload } from './saved-token-form'
import { createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import {
  createDialogHandle,
  Dialog,
  DialogContent,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { keepPreviousData, useIsMutating, useQuery } from '@tanstack/react-query'
import { parseAsInteger, useQueryState } from 'nuqs'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  Pagination,
  PaginationNavigation,
  PaginationNext,
  PaginationPageJump,
  PaginationPrevious,
} from '@/app/components/base/pagination'
import { consoleQuery } from '@/service/console'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import { AccountTable, AccountTableStatus } from '../account-table'
import DeleteToken from './delete-token'
import SavedTokenForm from './saved-token-form'
import ScopeDetails from './scope-details'
import TokenActions from './token-actions'
import TokenForm from './token-form'
import TokenTime from './token-time'

export default function PersonalAccessTokens() {
  const { t } = useTranslation(['accountSettings', 'common'])
  const [requestedPage, setRequestedPage] = useQueryState(
    'patPage',
    parseAsInteger.withDefault(1).withOptions({ history: 'push' }),
  )
  const createButtonRef = useRef<HTMLButtonElement | null>(null)
  const [formDialogHandle] = useState(() => createDialogHandle<SavedTokenFormPayload>())
  const [deleteDialogHandle] = useState(() =>
    createAlertDialogHandle<PersonalAccessTokenResponse>(),
  )
  const creating =
    useIsMutating({
      mutationKey: consoleQuery.account.personalAccessTokens.post.key({
        type: 'mutation',
      }),
    }) > 0
  const updating =
    useIsMutating({
      mutationKey: consoleQuery.account.personalAccessTokens.byTokenId.patch.key({
        type: 'mutation',
      }),
    }) > 0
  const page = Math.max(1, requestedPage)
  const query = useQuery(
    consoleQuery.account.personalAccessTokens.get.queryOptions({
      meta: { errorToast: false },
      input: { query: { page, limit: 20 } },
      placeholderData: keepPreviousData,
    }),
  )
  const loadErrorMessage = useRequestErrorMessage(
    query.error,
    t(($) => $['resourceAccessToken.loadError']),
  )
  const totalPages = query.data ? Math.ceil(query.data.total / query.data.limit) : 0
  const paged = totalPages > 1
  const correctedPage =
    query.isSuccess && !query.isFetching && !query.isPlaceholderData
      ? Math.min(page, Math.max(1, totalPages))
      : page

  useEffect(() => {
    if (correctedPage === requestedPage) return

    void setRequestedPage(correctedPage, { history: 'replace' })
  }, [correctedPage, requestedPage, setRequestedPage])

  return (
    <>
      <section className="mb-8" aria-labelledby="personal-access-tokens-heading">
        <div className="mb-4 flex items-center justify-between gap-4">
          <div>
            <h2
              id="personal-access-tokens-heading"
              className="system-sm-semibold text-text-secondary"
            >
              {t(($) => $['personalAccessToken.title'])}
            </h2>
            <p className="mt-1 body-xs-regular text-text-tertiary">
              {t(($) => $['personalAccessToken.description'])}
            </p>
          </div>
          <Dialog
            disablePointerDismissal
            onOpenChange={(open, details) => {
              if (!open && creating) details.cancel()
            }}
          >
            <DialogTrigger render={<Button ref={createButtonRef} variant="primary" />}>
              {t(($) => $['personalAccessToken.createButton'])}
            </DialogTrigger>
            <DialogContent className="w-150 has-data-pat-created:w-130">
              <TokenForm />
            </DialogContent>
          </Dialog>
        </div>
        <AccountTableStatus
          query={query}
          errorMessage={loadErrorMessage}
          emptyMessage={
            query.data?.total === 0 ? t(($) => $['personalAccessToken.noTokens']) : undefined
          }
        />
        {(query.isPending || (query.data && query.data.total > 0)) && (
          <AccountTable
            key={query.data?.page ?? page}
            caption={t(($) => $['personalAccessToken.title'])}
            minWidthClassName="min-w-200"
            busy={query.isFetching}
            fullHeight={paged}
            columns={
              <>
                <th className="w-3/16 px-3">{t(($) => $['resourceAccessToken.name'])}</th>
                <th className="w-1/4 px-3">{t(($) => $['personalAccessToken.access'])}</th>
                <th className="w-1/5 px-3">{t(($) => $['personalAccessToken.status'])}</th>
                <th className="px-3">{t(($) => $['personalAccessToken.expires'])}</th>
                <th className="px-3">{t(($) => $['personalAccessToken.lastUsed'])}</th>
                <th className="w-24 px-3 text-end">{t(($) => $['resourceAccessToken.actions'])}</th>
              </>
            }
          >
            <tbody inert={query.isPlaceholderData}>
              {query.isPending && (
                <tr className="h-16 border-t border-divider-regular">
                  <td className="px-3">
                    <SkeletonText className="w-24 system-xs-regular" />
                    <SkeletonText className="w-14 system-xs-regular" />
                  </td>
                  <td className="px-3">
                    <SkeletonText className="w-36 system-xs-regular" />
                  </td>
                  <td className="px-3">
                    <Skeleton className="h-6 w-14 rounded-full" />
                  </td>
                  <td className="px-3">
                    <SkeletonText className="w-16 system-xs-regular" />
                  </td>
                  <td className="px-3">
                    <SkeletonText className="w-16 system-xs-regular" />
                  </td>
                  <td className="px-2">
                    <div className="flex items-center justify-end gap-1">
                      <Skeleton className="size-5 rounded-md" />
                      <Skeleton className="size-5 rounded-md" />
                      <Skeleton className="size-5 rounded-md" />
                    </div>
                  </td>
                </tr>
              )}
              {query.data?.data.map((token) => (
                <tr key={token.id} className="h-16 border-t border-divider-regular">
                  <td className="px-3">
                    <div className="flex flex-col items-start">
                      <Dialog>
                        <Tooltip>
                          <TooltipTrigger
                            render={
                              <DialogTrigger className="max-w-full truncate font-medium underline underline-offset-2" />
                            }
                          >
                            {token.name}
                          </TooltipTrigger>
                          <TooltipContent>{token.name}</TooltipContent>
                        </Tooltip>
                        <DialogContent className="w-150 has-data-pat-created:w-130">
                          <ScopeDetails token={token} />
                        </DialogContent>
                      </Dialog>
                      <span className="font-mono system-xs-regular text-text-tertiary">
                        ••••{token.secret_last_four}
                      </span>
                    </div>
                  </td>
                  <td className="px-3">
                    <span>
                      {token.resource_scope_mode === 'all'
                        ? t(($) => $['personalAccessToken.allResources'])
                        : token.resource_scope_mode === 'none'
                          ? t(($) => $['personalAccessToken.none'])
                          : t(($) => $['personalAccessToken.resourcesCount'], {
                              count: token.resource_count,
                            })}
                    </span>
                    {' · '}
                    <span>
                      {token.workspace_scope_mode === 'all'
                        ? t(($) => $['personalAccessToken.allWorkspaces'])
                        : token.workspace_scope_mode === 'none'
                          ? t(($) => $['personalAccessToken.none'])
                          : t(($) => $['personalAccessToken.workspacesCount'], {
                              count: token.workspace_count,
                            })}
                    </span>
                  </td>
                  <td className="px-3">
                    <div className="flex flex-wrap gap-1">
                      <span
                        className={
                          token.status === 'expired'
                            ? 'rounded-full bg-background-section px-2.5 py-1 text-text-tertiary'
                            : 'rounded-full bg-components-badge-bg-green-soft px-2.5 py-1 text-text-success'
                        }
                      >
                        {token.status === 'expired'
                          ? t(($) => $['personalAccessToken.expired'])
                          : t(($) => $['personalAccessToken.active'])}
                      </span>
                      {token.unavailable_count > 0 && (
                        <span className="rounded-full bg-components-badge-bg-orange-soft px-2.5 py-1 text-text-warning">
                          {t(($) => $['personalAccessToken.unavailableCount'], {
                            count: token.unavailable_count,
                          })}
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-3">
                    <TokenTime value={token.expires_at} expiration />
                  </td>
                  <td className="px-3 text-text-tertiary">
                    <TokenTime value={token.last_used_at} />
                  </td>
                  <td className="px-2">
                    <TokenActions
                      token={token}
                      deleteDialogHandle={deleteDialogHandle}
                      formDialogHandle={formDialogHandle}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </AccountTable>
        )}
        {paged && (
          <Pagination
            className="mt-3 min-h-8 justify-end gap-3 px-0 py-0"
            aria-label={t(($) => $['personalAccessToken.title'])}
            page={page}
            totalPages={totalPages}
            onPageChange={(nextPage) => {
              if (!query.isPlaceholderData) void setRequestedPage(nextPage)
            }}
            labels={{
              previous: t(($) => $['resourceAccessToken.previous']),
              next: t(($) => $['resourceAccessToken.next']),
            }}
          >
            {query.isPlaceholderData && (
              <span role="status" className="me-auto system-xs-regular text-text-tertiary">
                {t(($) => $.loading, { ns: 'common' })}
              </span>
            )}
            <PaginationNavigation>
              <PaginationPrevious
                disabled={query.isPlaceholderData}
                focusableWhenDisabled={query.isPlaceholderData}
              />
              <PaginationPageJump
                disabled={query.isPlaceholderData}
                focusableWhenDisabled={query.isPlaceholderData}
              />
              <PaginationNext
                disabled={query.isPlaceholderData}
                focusableWhenDisabled={query.isPlaceholderData}
              />
            </PaginationNavigation>
          </Pagination>
        )}
      </section>
      <Dialog
        handle={formDialogHandle}
        disablePointerDismissal
        onOpenChange={(open, details) => {
          if (!open && (creating || updating) && details.reason !== 'imperative-action')
            details.cancel()
        }}
      >
        {({ payload }) => (
          <DialogContent
            className="w-150 has-data-pat-created:w-130"
            finalFocus={() => {
              const source = query.data?.data.find((token) => token.id === payload?.token.id)
              if (
                query.isPlaceholderData ||
                (payload?.duplicate && query.isFetching) ||
                !source ||
                (!payload?.duplicate && source.status === 'expired')
              )
                return createButtonRef.current
              return true
            }}
          >
            {payload && (
              <SavedTokenForm
                key={`${payload.token.id}:${payload.duplicate}`}
                {...payload}
                onSaved={() => formDialogHandle.close()}
              />
            )}
          </DialogContent>
        )}
      </Dialog>
      <DeleteToken handle={deleteDialogHandle} fallbackFocus={createButtonRef} />
    </>
  )
}
