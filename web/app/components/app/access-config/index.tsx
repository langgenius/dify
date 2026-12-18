'use client'

import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { AccessPolicyMemberBindingRemoval } from '@/app/components/access-rules-editor'
import { useMutation, useQuery, useSuspenseQueries } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import AccessRulesEditor from '@/app/components/access-rules-editor'
import { RESOURCE_ACCESS_SETTINGS_PAGE_SIZE } from '@/app/components/access-rules-editor/constants'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { getAppACLCapabilities } from '@/utils/permission'

type AppAccessConfigPageProps = {
  appId: string
}

type AppAccessConfigContentProps = {
  appId: string
  maintainerId: AppDetailWithSite['maintainer']
}

const AppAccessConfigContent = ({ appId, maintainerId }: AppAccessConfigContentProps) => {
  const { t } = useTranslation(['permission', 'navigation'])
  const locale = useLocale()
  const language = useMemo(() => getAccessControlTemplateLanguage(locale), [locale])
  const [currentPage, setCurrentPage] = useState(1)
  const [pageSize, setPageSize] = useState<number>(RESOURCE_ACCESS_SETTINGS_PAGE_SIZE)
  const resource = consoleQuery.workspaces.current.rbac.apps.byAppId
  const params = { app_id: appId }
  const { data: appAccessRulesResponse, isLoading: isLoadingAppAccessRules } = useQuery(
    resource.accessPolicy.get.queryOptions({ input: { params, query: { language } } }),
  )
  const {
    data: appUserAccessSettingsResponse,
    isLoading: isLoadingAppUserAccessSettings,
    isPlaceholderData: isChangingAppUserAccessSettingsPage,
  } = useQuery(
    resource.userAccessPolicies.get.queryOptions({
      input: { params, query: { language, limit: pageSize, page: currentPage, reverse: false } },
      placeholderData: keepPreviousDataForKey(
        resource.userAccessPolicies.get.key({ input: { params }, type: 'query' }),
      ),
    }),
  )
  const { data: appResourceWhitelist } = useQuery(
    resource.whitelist.get.queryOptions({ input: { params } }),
  )
  const { data: appResourceWhitelistConfig } = useQuery(
    resource.whitelistConfig.get.queryOptions({ input: { params } }),
  )
  const {
    mutate: updateAppAutomaticIncludeWorkspaceMembers,
    isPending: isUpdatingAppAutomaticIncludeWorkspaceMembers,
  } = useMutation(resource.whitelist.put.mutationOptions())
  const { mutate: updateAppUserAccessSettings } = useMutation(
    resource.users.byTargetAccountId.accessPolicies.put.mutationOptions(),
  )
  const {
    mutate: removeAppAccessPolicyMemberBinding,
    mutateAsync: removeAppAccessPolicyMemberBindingAsync,
  } = useMutation(resource.accessPolicies.byPolicyId.memberBindings.delete.mutationOptions())
  const [
    optimisticAutomaticIncludeWorkspaceMembers,
    setOptimisticAutomaticIncludeWorkspaceMembers,
  ] = useState<boolean | null>(null)
  const [updatingAccountId, setUpdatingAccountId] = useState<string | null>(null)

  const appAccessRules = appAccessRulesResponse?.items || []
  const appUserAccessSettings = appUserAccessSettingsResponse?.data ?? []
  const appUserAccessSettingsPagination = appUserAccessSettingsResponse?.pagination
  const isLoadingEmptyPage =
    appUserAccessSettings.length === 0 &&
    (isChangingAppUserAccessSettingsPage ||
      (currentPage > 1 &&
        currentPage > (appUserAccessSettingsPagination?.total_pages ?? currentPage)))
  const automaticIncludeWorkspaceMembers =
    optimisticAutomaticIncludeWorkspaceMembers ??
    appResourceWhitelistConfig?.automatic_include_workspace_members

  const handleAutomaticIncludeWorkspaceMembersChange = useCallback(
    (nextValue: boolean) => {
      if (nextValue === automaticIncludeWorkspaceMembers) return

      if (!nextValue) setCurrentPage(1)
      setOptimisticAutomaticIncludeWorkspaceMembers(nextValue)
      updateAppAutomaticIncludeWorkspaceMembers(
        {
          params: { app_id: appId },
          body: { automatic_include_workspace_members: nextValue },
        },
        {
          onError: () => setOptimisticAutomaticIncludeWorkspaceMembers(null),
          onSuccess: () => setOptimisticAutomaticIncludeWorkspaceMembers(null),
        },
      )
    },
    [appId, automaticIncludeWorkspaceMembers, updateAppAutomaticIncludeWorkspaceMembers],
  )

  const handleUserAccessPoliciesChange = useCallback(
    (accountId: string, accessPolicyIds: string[]) => {
      setUpdatingAccountId(accountId)
      updateAppUserAccessSettings(
        {
          params: { app_id: appId, target_account_id: accountId },
          body: { access_policy_ids: accessPolicyIds },
        },
        { onSettled: () => setUpdatingAccountId(null) },
      )
    },
    [appId, updateAppUserAccessSettings],
  )

  const handleAddAccessSubject = useCallback(
    (accountId: string, accessPolicyIds: string[]) => {
      if (automaticIncludeWorkspaceMembers) return

      const existingAccountCount =
        appUserAccessSettingsPagination?.total_count ??
        appResourceWhitelist?.account_ids?.length ??
        0
      const lastPageAfterAdd = Math.max(Math.ceil((existingAccountCount + 1) / pageSize), 1)

      setUpdatingAccountId(accountId)
      updateAppUserAccessSettings(
        {
          params: { app_id: appId, target_account_id: accountId },
          body: { access_policy_ids: accessPolicyIds },
        },
        {
          onSuccess: () => setCurrentPage(lastPageAfterAdd),
          onSettled: () => setUpdatingAccountId(null),
        },
      )
    },
    [
      appId,
      appResourceWhitelist?.account_ids?.length,
      appUserAccessSettingsPagination?.total_count,
      automaticIncludeWorkspaceMembers,
      pageSize,
      updateAppUserAccessSettings,
    ],
  )

  const handlePageSizeChange = useCallback((nextPageSize: number) => {
    setCurrentPage(1)
    setPageSize(nextPageSize)
  }, [])

  const handleRemoveAccessPolicyMemberBinding = useCallback(
    (accountId: string, accessPolicyId: string) => {
      if (automaticIncludeWorkspaceMembers) return

      const shouldReturnToPreviousPage =
        currentPage > 1 &&
        currentPage === appUserAccessSettingsPagination?.total_pages &&
        appUserAccessSettings.length === 1

      setUpdatingAccountId(accountId)
      removeAppAccessPolicyMemberBinding(
        {
          params: { app_id: appId, policy_id: accessPolicyId },
          body: { account_ids: [accountId] },
        },
        {
          onSuccess: () => {
            if (shouldReturnToPreviousPage) {
              setCurrentPage((page) => (page === currentPage ? page - 1 : page))
            }
          },
          onSettled: () => setUpdatingAccountId(null),
        },
      )
    },
    [
      appId,
      appUserAccessSettings.length,
      appUserAccessSettingsPagination?.total_pages,
      automaticIncludeWorkspaceMembers,
      currentPage,
      removeAppAccessPolicyMemberBinding,
    ],
  )

  const handleBatchRemoveAccessPolicyMemberBindings = useCallback(
    async (removals: AccessPolicyMemberBindingRemoval[]) => {
      if (automaticIncludeWorkspaceMembers) return

      const removedAccountCount = removals.reduce(
        (count, removal) => count + removal.accountIds.length,
        0,
      )
      const shouldReturnToPreviousPage =
        currentPage > 1 &&
        currentPage === appUserAccessSettingsPagination?.total_pages &&
        removedAccountCount >= appUserAccessSettings.length

      await Promise.all(
        removals.map(({ accessPolicyId, accountIds }) =>
          removeAppAccessPolicyMemberBindingAsync({
            params: { app_id: appId, policy_id: accessPolicyId },
            body: { account_ids: accountIds },
          }),
        ),
      )
      if (shouldReturnToPreviousPage) {
        setCurrentPage((page) => (page === currentPage ? page - 1 : page))
      }
    },
    [
      appId,
      appUserAccessSettings.length,
      appUserAccessSettingsPagination?.total_pages,
      automaticIncludeWorkspaceMembers,
      currentPage,
      removeAppAccessPolicyMemberBindingAsync,
    ],
  )

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden bg-background-default-subtle">
      <header className="flex min-h-15.5 shrink-0 flex-col justify-center px-6 py-3">
        <h1 className="system-xl-semibold text-text-primary">
          {t(($) => $['settings.resourceAccess'], { ns: 'navigation' })}
        </h1>
        <p className="mt-0.5 system-sm-regular text-text-tertiary">
          {t(($) => $['accessRule.appDescription'], { ns: 'permission' })}
        </p>
      </header>
      <div className="flex min-h-0 w-full max-w-240 flex-1 flex-col px-6 pt-8 pb-10 sm:ps-12.5 sm:pe-20">
        <AccessRulesEditor
          className="min-h-0 w-full flex-1"
          rules={appAccessRules}
          userAccessSettings={appUserAccessSettings}
          isLoadingRules={isLoadingAppAccessRules}
          isLoadingUserAccessSettings={isLoadingAppUserAccessSettings || isLoadingEmptyPage}
          automaticIncludeWorkspaceMembers={automaticIncludeWorkspaceMembers}
          automaticIncludeAccessPolicyName={
            appResourceWhitelistConfig?.automatic_include_access_policy_name
          }
          isUpdatingAutomaticIncludeWorkspaceMembers={isUpdatingAppAutomaticIncludeWorkspaceMembers}
          existingAccountIds={appResourceWhitelist?.account_ids}
          currentPage={appUserAccessSettingsPagination?.current_page ?? currentPage}
          pageSize={pageSize}
          totalCount={appUserAccessSettingsPagination?.total_count}
          totalPages={appUserAccessSettingsPagination?.total_pages ?? 0}
          isChangingPage={isChangingAppUserAccessSettingsPage}
          updatingAccountId={updatingAccountId}
          maintainerId={maintainerId}
          onAutomaticIncludeWorkspaceMembersChange={handleAutomaticIncludeWorkspaceMembersChange}
          onPageChange={setCurrentPage}
          onPageSizeChange={handlePageSizeChange}
          onUserAccessPoliciesChange={handleUserAccessPoliciesChange}
          onRemoveAccessPolicyMemberBinding={handleRemoveAccessPolicyMemberBinding}
          onBatchRemoveAccessPolicyMemberBindings={handleBatchRemoveAccessPolicyMemberBindings}
          onAddAccessSubject={handleAddAccessSubject}
        />
      </div>
    </div>
  )
}

const AppAccessConfigPage = ({ appId }: AppAccessConfigPageProps) => {
  const [{ data: systemFeatures }, { data: userProfile }, { data: appDetail }] = useSuspenseQueries(
    {
      queries: [
        systemFeaturesQueryOptions(),
        userProfileQueryOptions(),
        consoleQuery.apps.byAppId.get.queryOptions({
          input: { params: { app_id: appId } },
        }),
      ],
    },
  )
  const currentUserId = userProfile.profile.id
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const isRbacEnabled = systemFeatures.rbac_enabled
  const appACLCapabilities = useMemo(
    () =>
      getAppACLCapabilities(appDetail.permission_keys, {
        currentUserId,
        resourceMaintainer: appDetail.maintainer,
        workspacePermissionKeys,
        isRbacEnabled,
      }),
    [
      appDetail.maintainer,
      appDetail.permission_keys,
      currentUserId,
      isRbacEnabled,
      workspacePermissionKeys,
    ],
  )

  if (appDetail.mode === 'agent' || !appACLCapabilities.canAccessConfig) return null

  return <AppAccessConfigContent appId={appId} maintainerId={appDetail.maintainer} />
}

export default AppAccessConfigPage
