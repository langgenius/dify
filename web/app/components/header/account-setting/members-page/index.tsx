'use client'
import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { DialogActions } from '@langgenius/dify-ui/dialog'
import type { Invitee } from './invited-row'
import {
  AlertDialog,
  AlertDialogBody,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Dialog, DialogContent, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Pagination } from '@langgenius/dify-ui/pagination'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { isDefinedError } from '@orpc/client'
import {
  keepPreviousData,
  useMutation,
  usePrefetchQuery,
  useQuery,
  useSuspenseQueries,
  useSuspenseQuery,
} from '@tanstack/react-query'
import { useDebounce } from 'ahooks'
import { useAtomValue } from 'jotai'
import { Suspense, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { SearchInput } from '@/app/components/base/search-input'
import { SkeletonRectangle } from '@/app/components/base/skeleton'
import { WorkspaceAvatar } from '@/app/components/base/workspace-avatar'
import { getCountQuota, isQuotaReached } from '@/app/components/billing/quota'
import UpgradeBtn from '@/app/components/billing/upgrade-btn'
import { toast } from '@/app/notifications'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import {
  currentWorkspaceAtom,
  currentWorkspaceIdAtom,
  isCurrentWorkspaceOwnerAtom,
} from '@/context/workspace-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { isContactsManagementEnabled } from '@/features/contacts/management/feature-flag'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { getAccessControlTemplateLanguage, LanguagesSupported } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { getAdjacentFocusTargets } from '@/utils/get-adjacent-focus-targets'
import { hasPermission } from '@/utils/permission'
import { EditWorkspaceContent } from './edit-workspace-content'
import { InviteModal } from './invite-modal'
import { InvitedRow } from './invited-row'
import { MemberDetailsContent } from './member-details-content'
import { MemberRow } from './member-row'
import { MembersHeaderCard } from './members-header-card'
import { MembersPageSkeleton } from './members-page-skeleton'

const MEMBERS_PAGE_SIZE = 20
const LOADING_ROW_KEYS = ['first', 'second', 'third']

const revealRow = (row: HTMLTableRowElement | null) => row?.scrollIntoView({ block: 'nearest' })

type MembersLanguage = ReturnType<typeof getAccessControlTemplateLanguage>

const membersQueryOptions = (
  language: MembersLanguage,
  { page = 1, keyword }: { page?: number; keyword?: string } = {},
) =>
  consoleQuery.workspaces.current.members.paginated.get.queryOptions({
    input: {
      query: {
        page,
        limit: MEMBERS_PAGE_SIZE,
        include_roles: true,
        language,
        ...(keyword ? { keyword } : {}),
      },
    },
    staleTime: 0,
  })

const pendingInvitationsQueryOptions = (workspaceId: string) =>
  consoleQuery.workspaces.byWorkspaceId.members.pendingInvitations.get.queryOptions({
    input: { params: { workspace_id: workspaceId } },
    staleTime: 0,
  })

const PendingInvitationsPrefetch = ({ workspaceId }: { workspaceId: string }) => {
  usePrefetchQuery(pendingInvitationsQueryOptions(workspaceId))
  return null
}

type MembersPageContentProps = {
  language: MembersLanguage
  canManageMembers: boolean
}

const MembersPageContent = ({ language, canManageMembers }: MembersPageContentProps) => {
  const { t } = useTranslation([
    'billing',
    'common',
    'workspaceMembers',
    'accountSettings',
    'permission',
    'navigation',
    'contacts',
  ])
  const describeRequestError = useRequestErrorDescriber()
  const locale = useLocale()

  const { data: userProfileEmail } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.email,
  })
  const currentWorkspace = useAtomValue(currentWorkspaceAtom)
  const isCurrentWorkspaceOwner = useAtomValue(isCurrentWorkspaceOwnerAtom)
  const { data: features } = useSuspenseQuery({
    ...consoleQuery.features.get.queryOptions(),
    select: (data) => ({
      plan: data.billing.subscription.plan,
      members: getCountQuota(data.members),
      is_allow_transfer_workspace: data.is_allow_transfer_workspace,
    }),
  })
  const invitationQueries: Array<ReturnType<typeof pendingInvitationsQueryOptions>> =
    canManageMembers && currentWorkspace.id
      ? [pendingInvitationsQueryOptions(currentWorkspace.id)]
      : []
  const invitations = useSuspenseQueries({
    queries: invitationQueries,
    combine: (results) => results.flatMap(({ data }) => data.invitations),
  })
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const [page, setPage] = useState(1)
  const [searchText, setSearchText] = useState('')
  const debouncedSearchText = useDebounce(searchText.trim(), { wait: 300 })
  const membersQuery = useQuery({
    ...membersQueryOptions(language, {
      page,
      keyword: debouncedSearchText || undefined,
    }),
    placeholderData: keepPreviousData,
  })
  const accounts = membersQuery.data?.data ?? []
  const total = membersQuery.data?.total ?? 0
  const totalPages = Math.ceil(total / MEMBERS_PAGE_SIZE)
  const lastPage = Math.max(1, totalPages)
  if (membersQuery.isSuccess && !membersQuery.isPlaceholderData && page > lastPage)
    setPage(lastPage)
  const [invitedEmails, setInvitedEmails] = useState<ReadonlySet<string>>(() => new Set())
  const workspaceNameInputRef = useRef<HTMLInputElement>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const [removeDialog] = useState(() =>
    createAlertDialogHandle<{
      member: AccountWithRoleResponse
      adjacentFocusTargets: HTMLElement[]
      fallbackFocus: { current: HTMLElement | null }
    }>(),
  )
  const removal = useMutation(
    consoleQuery.workspaces.current.members.byMemberId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const joinedAccounts = accounts.filter((account) => account.status !== 'pending')
  const pendingAccounts = accounts.filter((account) => account.status === 'pending')

  const memberLimit =
    features.plan !== 'team' && features.members.limit !== 'unlimited'
      ? features.members.limit
      : null
  const detailsActionsRef = useRef<DialogActions>(null)

  const normalizedSearch = debouncedSearchText.toLowerCase()
  const visibleInvitations =
    page === 1
      ? normalizedSearch
        ? invitations.filter((invitation) =>
            invitation.email.toLowerCase().includes(normalizedSearch),
          )
        : invitations
      : []

  const invitees: Invitee[] = [
    ...pendingAccounts.map((account) => ({
      email: account.email,
      role: account.roles?.[0]?.id ?? account.role,
      roleName: account.roles?.[0]?.name ?? account.role,
    })),
    ...visibleInvitations.map((invitation) => ({
      email: invitation.email,
      role: invitation.role,
      roleName: invitation.role,
      expiresAt: invitation.expires_at,
    })),
  ]
  const workspaceTotal = membersQuery.data?.workspace_total ?? 0
  const workspacePendingAccounts = membersQuery.data?.workspace_pending ?? 0
  const joinedCount = Math.max(0, workspaceTotal - workspacePendingAccounts)
  const invitedCount = workspacePendingAccounts + invitations.length
  const usedSeats = workspaceTotal + invitations.length
  const hasLoadError =
    membersQuery.isError && (!membersQuery.data || membersQuery.isPlaceholderData)
  const isSwitchingMemberList =
    searchText.trim() !== debouncedSearchText || membersQuery.isPlaceholderData
  const columnCount = canManageMembers ? 4 : 3
  const isMemberFull =
    features.plan !== 'team' && isQuotaReached({ usage: usedSeats, limit: features.members.limit })
  const [revokeDialog] = useState(() => createAlertDialogHandle<Invitee>())
  const revocation = useMutation(
    consoleQuery.workspaces.byWorkspaceId.members.pendingInvitations.revoke.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const isInvitationGone = (error: typeof revocation.error) =>
    isDefinedError(error) && error.code === 'pending_invitation_not_found'
  const revocationError =
    revocation.isError && !isInvitationGone(revocation.error)
      ? describeRequestError(
          revocation.error,
          t(($) => $['api.actionFailed'], { ns: 'common' }),
        )
      : null
  const roleColumnLabel = systemFeatures.rbac_enabled
    ? t(($) => $['members.roles'], { ns: 'workspaceMembers' })
    : t(($) => $['members.role'], { ns: 'workspaceMembers' })

  const roleUpdate = useMutation(
    consoleQuery.workspaces.current.rbac.members.byMemberId.rbacRoles.put.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  const canAssignRoles = (member: AccountWithRoleResponse) =>
    canManageMembers && member.role !== 'owner' && member.email !== userProfileEmail

  return (
    <Dialog<AccountWithRoleResponse>
      actionsRef={detailsActionsRef}
      onOpenChange={(open, details) => {
        if (open) roleUpdate.reset()
        else if (roleUpdate.isPending && details.reason !== 'imperative-action') details.cancel()
      }}
    >
      {({ payload: member }) => (
        <>
          <div className="flex flex-col">
            <MembersHeaderCard>
              <div className="flex min-w-0 grow basis-48 items-center gap-3">
                <WorkspaceAvatar name={currentWorkspace.name} size="2xl" className="shrink-0" />
                <div className="min-w-0 grow">
                  <div className="flex items-center gap-1 system-md-semibold text-text-secondary">
                    <span className="min-w-0 wrap-anywhere">{currentWorkspace?.name}</span>
                    {isCurrentWorkspaceOwner && (
                      <span className="shrink-0">
                        <Dialog>
                          <Tooltip>
                            <TooltipTrigger
                              render={
                                <DialogTrigger
                                  render={
                                    <IconButton
                                      aria-label={t(($) => $['account.editWorkspaceInfo'], {
                                        ns: 'accountSettings',
                                      })}
                                    >
                                      <span
                                        aria-hidden
                                        className="i-ri-pencil-line size-4 text-text-tertiary"
                                      />
                                    </IconButton>
                                  }
                                />
                              }
                            />
                            <TooltipContent>
                              {t(($) => $['account.editWorkspaceInfo'], { ns: 'accountSettings' })}
                            </TooltipContent>
                          </Tooltip>
                          <DialogContent
                            initialFocus={workspaceNameInputRef}
                            backdropProps={{ forceRender: true }}
                          >
                            <EditWorkspaceContent inputRef={workspaceNameInputRef} />
                          </DialogContent>
                        </Dialog>
                      </span>
                    )}
                  </div>
                  <div className="mt-1 system-xs-medium text-text-tertiary">
                    {memberLimit !== null ? (
                      <div className="flex flex-wrap gap-x-1">
                        <div>
                          {t(($) => $['plansCommon.member'], { ns: 'billing' })}
                          {locale !== LanguagesSupported[1] && usedSeats > 1 && 's'}
                        </div>
                        <div className="flex gap-x-1">
                          <span>{usedSeats}</span>
                          <span>/</span>
                          <span>{memberLimit}</span>
                        </div>
                        {invitedCount > 0 && (
                          <div>
                            ·{' '}
                            {t(($) => $['members.seatsIncludingInvited'], {
                              ns: 'workspaceMembers',
                              count: invitedCount,
                            })}
                          </div>
                        )}
                      </div>
                    ) : (
                      <div className="flex gap-x-1">
                        <div className="shrink-0">{joinedCount}</div>
                        <div>
                          {t(($) => $['plansCommon.memberAfter'], { ns: 'billing' })}
                          {locale !== LanguagesSupported[1] && joinedCount > 1 && 's'}
                        </div>
                        {invitedCount > 0 && (
                          <div>
                            ·{' '}
                            {t(($) => $['members.invitedCount'], {
                              ns: 'workspaceMembers',
                              count: invitedCount,
                            })}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                {isMemberFull && <UpgradeBtn className="shrink-0" loc="member-invite" />}
                {canManageMembers && (
                  <div className="shrink-0">
                    <InviteModal onSend={(emails) => setInvitedEmails(new Set(emails))} />
                  </div>
                )}
              </div>
            </MembersHeaderCard>
            <div className="mb-3 flex items-center justify-end">
              <SearchInput
                className="w-60 max-w-full"
                placeholder={t(($) => $['placeholder.search'], { ns: 'common' })}
                value={searchText}
                onValueChange={(value) => {
                  setSearchText(value)
                  setPage(1)
                }}
              />
            </div>
            <div
              ref={listRef}
              tabIndex={-1}
              role="region"
              aria-label={t(($) => $['settings.members'], { ns: 'navigation' })}
              className="overflow-x-auto focus-visible:outline-2 focus-visible:outline-state-accent-solid"
            >
              <table className="w-full min-w-150 table-fixed text-start">
                <colgroup>
                  <col className="w-65" />
                  <col className="w-30" />
                  <col />
                  {canManageMembers && <col className="w-12" />}
                </colgroup>
                <thead>
                  <tr className="border-b border-divider-regular">
                    <th className="px-3 py-1.75 text-start system-xs-medium-uppercase text-text-tertiary">
                      {t(($) => $['members.name'], { ns: 'workspaceMembers' })}
                    </th>
                    <th className="py-1.75 text-start system-xs-medium-uppercase text-text-tertiary">
                      {t(($) => $['members.lastActive'], { ns: 'workspaceMembers' })}
                    </th>
                    <th className="px-3 py-1.75 text-start system-xs-medium-uppercase text-text-tertiary">
                      {roleColumnLabel}
                    </th>
                    {canManageMembers && <td />}
                  </tr>
                </thead>
                <tbody
                  aria-busy={(!hasLoadError && isSwitchingMemberList) || undefined}
                  className={cn(
                    !hasLoadError &&
                      isSwitchingMemberList &&
                      'pointer-events-none opacity-60 transition-opacity',
                  )}
                >
                  {membersQuery.isPending ? (
                    LOADING_ROW_KEYS.map((key) => (
                      <tr key={key} aria-hidden className="border-b border-divider-subtle">
                        <td className="px-3 py-2">
                          <div className="flex items-center gap-2">
                            <SkeletonRectangle className="my-0 size-6 shrink-0 rounded-full" />
                            <div className="flex grow flex-col gap-1.5 py-1">
                              <SkeletonRectangle className="my-0 w-32" />
                              <SkeletonRectangle className="my-0 w-40" />
                            </div>
                          </div>
                        </td>
                        <td className="py-2">
                          <SkeletonRectangle className="my-0 w-14" />
                        </td>
                        <td className="px-3 py-2">
                          <SkeletonRectangle className="my-0 h-5 w-14 rounded-md" />
                        </td>
                        {canManageMembers && <td />}
                      </tr>
                    ))
                  ) : hasLoadError ? (
                    <tr>
                      <td colSpan={columnCount} className="px-3 py-8 text-center">
                        <div className="flex flex-col items-center gap-2">
                          <p role="alert" className="system-sm-regular text-text-tertiary">
                            {describeRequestError(
                              membersQuery.error,
                              t(($) => $['api.actionFailed'], { ns: 'common' }),
                            )}
                          </p>
                          <Button
                            variant="secondary"
                            size="small"
                            onClick={() => void membersQuery.refetch()}
                          >
                            {t(($) => $['operation.retry'], { ns: 'common' })}
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ) : joinedAccounts.length === 0 && invitees.length === 0 ? (
                    <tr>
                      <td
                        colSpan={columnCount}
                        className="px-3 py-8 text-center system-sm-regular text-text-tertiary"
                      >
                        {t(($) => $.noData, { ns: 'common' })}
                      </td>
                    </tr>
                  ) : (
                    <>
                      {joinedAccounts.map((account) => (
                        <MemberRow
                          key={account.id}
                          ref={
                            invitedEmails.has(account.email.toLowerCase()) ? revealRow : undefined
                          }
                          member={account}
                          onRemove={(row) => {
                            if (isSwitchingMemberList) return
                            const adjacentFocusTargets = getAdjacentFocusTargets(row, (sibling) =>
                              sibling.querySelector<HTMLButtonElement>(
                                'button[aria-haspopup="dialog"]',
                              ),
                            )
                            removeDialog.openWithPayload({
                              member: account,
                              adjacentFocusTargets,
                              fallbackFocus: { current: null },
                            })
                          }}
                          isCurrentUser={userProfileEmail === account.email}
                          canManage={canManageMembers}
                          canTransferOwnership={
                            isCurrentWorkspaceOwner && features.is_allow_transfer_workspace
                          }
                          allowMultipleRoles={systemFeatures.rbac_enabled}
                        />
                      ))}
                      {invitees.map((invitee) => (
                        <InvitedRow
                          key={invitee.email}
                          ref={
                            invitedEmails.has(invitee.email.toLowerCase()) ? revealRow : undefined
                          }
                          invitee={invitee}
                          canManage={canManageMembers}
                          onRevoke={() => {
                            if (isSwitchingMemberList) return
                            revocation.reset()
                            revokeDialog.openWithPayload(invitee)
                          }}
                        />
                      ))}
                    </>
                  )}
                </tbody>
              </table>
            </div>
            {totalPages > 1 && (
              <Pagination
                page={page}
                totalPages={totalPages}
                onPageChange={setPage}
                className="px-0 pt-3 pb-0"
                labels={{
                  previous: t(($) => $['pagination.previous'], { ns: 'common' }),
                  next: t(($) => $['pagination.next'], { ns: 'common' }),
                  editPageNumber: (currentPage, pageCount) =>
                    t(($) => $['pagination.editPageNumber'], {
                      ns: 'common',
                      page: currentPage,
                      totalPages: pageCount,
                    }),
                  pageNumberInput: t(($) => $['pagination.pageNumber'], { ns: 'common' }),
                }}
              />
            )}
          </div>
          <AlertDialog
            handle={revokeDialog}
            onOpenChange={(open, details) => {
              if (!open && revocation.isPending && details.reason !== 'imperative-action')
                details.cancel()
            }}
          >
            {({ payload: invitee }) => (
              <AlertDialogContent
                backdropProps={{ forceRender: true }}
                finalFocus={() => {
                  if (!revocation.isSuccess) return true
                  listRef.current?.focus({ preventScroll: true })
                  return false
                }}
              >
                <AlertDialogHeader>
                  <AlertDialogTitle>
                    {t(($) => $['members.revokeInvitationTitle'], {
                      ns: 'workspaceMembers',
                      email: invitee?.email ?? '',
                    })}
                  </AlertDialogTitle>
                  <AlertDialogDescription>
                    {t(($) => $['members.revokeInvitationDescription'], {
                      ns: 'workspaceMembers',
                    })}
                  </AlertDialogDescription>
                </AlertDialogHeader>
                {revocationError && (
                  <AlertDialogBody>
                    <p role="alert" className="text-text-destructive">
                      {revocationError}
                    </p>
                  </AlertDialogBody>
                )}
                <AlertDialogFooter>
                  <AlertDialogCancelButton disabled={revocation.isPending}>
                    {t(($) => $['operation.cancel'], { ns: 'common' })}
                  </AlertDialogCancelButton>
                  <AlertDialogConfirmButton
                    loading={revocation.isPending}
                    onClick={() => {
                      if (!invitee || revocation.isPending) return
                      revocation.mutate(
                        {
                          params: { workspace_id: currentWorkspace.id },
                          body: { email: invitee.email },
                        },
                        {
                          onSuccess: () => revokeDialog.close(),
                          onError: (error) => {
                            if (!isInvitationGone(error)) return
                            revokeDialog.close()
                            toast.warning(
                              t(($) => $['members.invitationNoLongerPending'], {
                                ns: 'workspaceMembers',
                                email: invitee.email,
                              }),
                            )
                          },
                        },
                      )
                    }}
                  >
                    {t(($) => $['members.revokeInvitation'], { ns: 'workspaceMembers' })}
                  </AlertDialogConfirmButton>
                </AlertDialogFooter>
              </AlertDialogContent>
            )}
          </AlertDialog>
          <AlertDialog
            handle={removeDialog}
            onOpenChange={(open, details) => {
              if (!open && removal.isPending && details.reason !== 'imperative-action')
                details.cancel()
            }}
            onOpenChangeComplete={(open) => {
              if (!open) {
                removal.reset()
              }
            }}
          >
            {({ payload }) => {
              const showContactsRemovalDesign = Boolean(
                payload && isContactsManagementEnabled() && payload.member.status !== 'pending',
              )
              const memberName = payload?.member.name || payload?.member.email || ''
              return (
                <AlertDialogContent
                  backdropProps={{ forceRender: true }}
                  className={showContactsRemovalDesign ? 'w-110' : undefined}
                  finalFocus={() => {
                    const fallback = payload?.fallbackFocus.current
                    if (!fallback) return true
                    const target =
                      payload.adjacentFocusTargets.find((element) => element.isConnected) ??
                      fallback
                    target.focus({ preventScroll: true })
                    return false
                  }}
                >
                  <>
                    {showContactsRemovalDesign && payload ? (
                      <>
                        <AlertDialogHeader>
                          <AlertDialogTitle>
                            {t(
                              ($) =>
                                $[
                                  currentWorkspace.name
                                    ? 'memberRemoval.workspaceTitle'
                                    : 'memberRemoval.title'
                                ],
                              {
                                ns: 'contacts',
                                memberName,
                                workspaceName: currentWorkspace.name,
                              },
                            )}
                          </AlertDialogTitle>
                        </AlertDialogHeader>
                        <AlertDialogBody className="flex flex-col gap-2">
                          <div className="flex items-center gap-2.5 rounded-xl bg-background-section-burn py-2 ps-3 pe-2">
                            <Avatar size="md">
                              <AvatarImage src={payload.member.avatar_url || undefined} alt="" />
                              <AvatarFallback aria-hidden>
                                {memberName[0]?.toLocaleUpperCase()}
                              </AvatarFallback>
                            </Avatar>
                            <div className="min-w-0 py-0.5">
                              <div className="system-md-medium wrap-break-word text-text-secondary">
                                {memberName}
                              </div>
                              <div className="system-xs-regular wrap-anywhere text-text-tertiary">
                                {payload.member.email}
                              </div>
                            </div>
                          </div>
                          <AlertDialogDescription render={<div />}>
                            <p>
                              {t(($) => $['memberRemoval.accessImpact'], {
                                ns: 'contacts',
                                memberName,
                              })}
                            </p>
                            <p>{t(($) => $['memberRemoval.contentImpact'], { ns: 'contacts' })}</p>
                          </AlertDialogDescription>
                          {removal.isError && (
                            <p role="alert" className="text-text-destructive">
                              {describeRequestError(
                                removal.error,
                                t(($) => $['api.actionFailed'], { ns: 'common' }),
                              )}
                            </p>
                          )}
                        </AlertDialogBody>
                      </>
                    ) : (
                      <>
                        <AlertDialogHeader>
                          <AlertDialogTitle>
                            {t(($) => $['members.removeFromTeamConfirmTitle'], {
                              ns: 'workspaceMembers',
                              memberName: payload?.member.name || payload?.member.email || '',
                            })}
                          </AlertDialogTitle>
                          <AlertDialogDescription>
                            {t(($) => $['members.removeFromTeamConfirmDescription'], {
                              ns: 'workspaceMembers',
                            })}
                          </AlertDialogDescription>
                        </AlertDialogHeader>
                        {removal.isError && (
                          <AlertDialogBody>
                            <p role="alert" className="text-text-destructive">
                              {describeRequestError(
                                removal.error,
                                t(($) => $['api.actionFailed'], { ns: 'common' }),
                              )}
                            </p>
                          </AlertDialogBody>
                        )}
                      </>
                    )}
                    <AlertDialogFooter>
                      <AlertDialogCancelButton disabled={removal.isPending}>
                        {t(($) => $['operation.cancel'], { ns: 'common' })}
                      </AlertDialogCancelButton>
                      <AlertDialogConfirmButton
                        loading={removal.isPending}
                        onClick={() => {
                          if (!payload || removal.isPending) return
                          removal.mutate(
                            { params: { member_id: payload.member.id } },
                            {
                              onSuccess: () => {
                                payload.fallbackFocus.current = listRef.current
                                removeDialog.close()
                              },
                            },
                          )
                        }}
                      >
                        {showContactsRemovalDesign
                          ? t(($) => $['memberRemoval.remove'], { ns: 'contacts' })
                          : t(($) => $['operation.confirm'], { ns: 'common' })}
                      </AlertDialogConfirmButton>
                    </AlertDialogFooter>
                  </>
                </AlertDialogContent>
              )
            }}
          </AlertDialog>
          <DialogContent className="w-110" backdropProps={{ forceRender: true }}>
            {member && (
              <form
                className="contents"
                key={member.id}
                onSubmit={(event) => {
                  event.preventDefault()
                  if (!canAssignRoles(member) || roleUpdate.isPending) return
                  const roleIds = new FormData(event.currentTarget).getAll('roleId').map(String)
                  roleUpdate.mutate(
                    { params: { member_id: member.id }, body: { role_ids: roleIds } },
                    { onSuccess: () => detailsActionsRef.current?.close() },
                  )
                }}
              >
                <fieldset className="contents" disabled={roleUpdate.isPending}>
                  <MemberDetailsContent
                    member={member}
                    canAssignRoles={canAssignRoles(member)}
                    saving={roleUpdate.isPending}
                    allowMultipleRoles={systemFeatures.rbac_enabled}
                  />
                </fieldset>
                {roleUpdate.isError && (
                  <p role="alert">
                    {describeRequestError(
                      roleUpdate.error,
                      t(($) => $['api.actionFailed'], { ns: 'common' }),
                    )}
                  </p>
                )}
              </form>
            )}
          </DialogContent>
        </>
      )}
    </Dialog>
  )
}

export function MembersPage() {
  const language = getAccessControlTemplateLanguage(useLocale())
  const workspaceId = useAtomValue(currentWorkspaceIdAtom)
  const canManageMembers = hasPermission(
    useAtomValue(workspacePermissionKeysAtom),
    'workspace.member.manage',
  )
  usePrefetchQuery(membersQueryOptions(language))
  usePrefetchQuery(consoleQuery.features.get.queryOptions())

  return (
    <>
      {canManageMembers && workspaceId && <PendingInvitationsPrefetch workspaceId={workspaceId} />}
      <Suspense fallback={<MembersPageSkeleton />}>
        <MembersPageContent language={language} canManageMembers={canManageMembers} />
      </Suspense>
    </>
  )
}
