'use client'

import type { AccessPolicyMemberBindingRemoval } from '@/app/components/access-rules-editor'
import { useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import AccessRulesEditor from '@/app/components/access-rules-editor'
import { RESOURCE_ACCESS_SETTINGS_PAGE_SIZE } from '@/app/components/access-rules-editor/constants'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { useDatasetDetailContextWithSelector } from '@/context/dataset-detail'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { getDatasetACLCapabilities } from '@/utils/permission'

type DatasetAccessConfigPageProps = {
  datasetId: string
}

const DatasetAccessConfigPage = ({ datasetId }: DatasetAccessConfigPageProps) => {
  const { t } = useTranslation(['permission', 'navigation'])
  const locale = useLocale()
  const language = useMemo(() => getAccessControlTemplateLanguage(locale), [locale])
  const [currentPage, setCurrentPage] = useState(1)
  const [pageSize, setPageSize] = useState<number>(RESOURCE_ACCESS_SETTINGS_PAGE_SIZE)
  const dataset = useDatasetDetailContextWithSelector((state) => state.dataset)
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const { data: isRbacEnabled } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ rbac_enabled }) => rbac_enabled,
  })
  const canAccessConfig = getDatasetACLCapabilities(dataset?.permission_keys, {
    currentUserId,
    resourceMaintainer: dataset?.maintainer,
    workspacePermissionKeys,
    isRbacEnabled,
  }).canAccessConfig
  const resource = consoleQuery.workspaces.current.rbac.datasets.byDatasetId
  const params = { dataset_id: datasetId }
  const { data: datasetAccessRulesResponse, isLoading: isLoadingDatasetAccessRules } = useQuery(
    resource.accessPolicy.get.queryOptions({
      input: { params, query: { language } },
      enabled: canAccessConfig,
    }),
  )
  const {
    data: datasetUserAccessSettingsResponse,
    isLoading: isLoadingDatasetUserAccessSettings,
    isPlaceholderData: isChangingDatasetUserAccessSettingsPage,
  } = useQuery(
    resource.userAccessPolicies.get.queryOptions({
      input: { params, query: { language, limit: pageSize, page: currentPage, reverse: false } },
      enabled: canAccessConfig,
      placeholderData: keepPreviousDataForKey(
        resource.userAccessPolicies.get.key({ input: { params }, type: 'query' }),
      ),
    }),
  )
  const { data: datasetResourceWhitelist } = useQuery(
    resource.whitelist.get.queryOptions({ input: { params }, enabled: canAccessConfig }),
  )
  const { data: datasetResourceWhitelistConfig } = useQuery(
    resource.whitelistConfig.get.queryOptions({ input: { params }, enabled: canAccessConfig }),
  )
  const {
    mutate: updateDatasetAutomaticIncludeWorkspaceMembers,
    isPending: isUpdatingDatasetAutomaticIncludeWorkspaceMembers,
  } = useMutation(resource.whitelist.put.mutationOptions())
  const { mutate: updateDatasetUserAccessSettings } = useMutation(
    resource.users.byTargetAccountId.accessPolicies.put.mutationOptions(),
  )
  const {
    mutate: removeDatasetAccessPolicyMemberBinding,
    mutateAsync: removeDatasetAccessPolicyMemberBindingAsync,
  } = useMutation(resource.accessPolicies.byPolicyId.memberBindings.delete.mutationOptions())
  const [
    optimisticAutomaticIncludeWorkspaceMembers,
    setOptimisticAutomaticIncludeWorkspaceMembers,
  ] = useState<boolean | null>(null)
  const [updatingAccountId, setUpdatingAccountId] = useState<string | null>(null)

  const datasetAccessRules = datasetAccessRulesResponse?.items || []
  const datasetUserAccessSettings = datasetUserAccessSettingsResponse?.data ?? []
  const datasetUserAccessSettingsPagination = datasetUserAccessSettingsResponse?.pagination
  const isLoadingEmptyPage =
    datasetUserAccessSettings.length === 0 &&
    (isChangingDatasetUserAccessSettingsPage ||
      (currentPage > 1 &&
        currentPage > (datasetUserAccessSettingsPagination?.total_pages ?? currentPage)))
  const automaticIncludeWorkspaceMembers =
    optimisticAutomaticIncludeWorkspaceMembers ??
    datasetResourceWhitelistConfig?.automatic_include_workspace_members

  const handleAutomaticIncludeWorkspaceMembersChange = useCallback(
    (nextValue: boolean) => {
      if (!canAccessConfig) return
      if (nextValue === automaticIncludeWorkspaceMembers) return

      if (!nextValue) setCurrentPage(1)
      setOptimisticAutomaticIncludeWorkspaceMembers(nextValue)
      updateDatasetAutomaticIncludeWorkspaceMembers(
        {
          params: { dataset_id: datasetId },
          body: { automatic_include_workspace_members: nextValue },
        },
        {
          onError: () => setOptimisticAutomaticIncludeWorkspaceMembers(null),
          onSuccess: () => setOptimisticAutomaticIncludeWorkspaceMembers(null),
        },
      )
    },
    [
      automaticIncludeWorkspaceMembers,
      canAccessConfig,
      datasetId,
      updateDatasetAutomaticIncludeWorkspaceMembers,
    ],
  )

  const handleUserAccessPoliciesChange = useCallback(
    (accountId: string, accessPolicyIds: string[]) => {
      if (!canAccessConfig) return

      setUpdatingAccountId(accountId)
      updateDatasetUserAccessSettings(
        {
          params: { dataset_id: datasetId, target_account_id: accountId },
          body: { access_policy_ids: accessPolicyIds },
        },
        { onSettled: () => setUpdatingAccountId(null) },
      )
    },
    [canAccessConfig, datasetId, updateDatasetUserAccessSettings],
  )

  const handleAddAccessSubject = useCallback(
    (accountId: string, accessPolicyIds: string[]) => {
      if (!canAccessConfig) return
      if (automaticIncludeWorkspaceMembers) return

      const existingAccountCount =
        datasetUserAccessSettingsPagination?.total_count ??
        datasetResourceWhitelist?.account_ids?.length ??
        0
      const lastPageAfterAdd = Math.max(Math.ceil((existingAccountCount + 1) / pageSize), 1)

      setUpdatingAccountId(accountId)
      updateDatasetUserAccessSettings(
        {
          params: { dataset_id: datasetId, target_account_id: accountId },
          body: { access_policy_ids: accessPolicyIds },
        },
        {
          onSuccess: () => setCurrentPage(lastPageAfterAdd),
          onSettled: () => setUpdatingAccountId(null),
        },
      )
    },
    [
      canAccessConfig,
      datasetId,
      datasetResourceWhitelist?.account_ids?.length,
      datasetUserAccessSettingsPagination?.total_count,
      automaticIncludeWorkspaceMembers,
      pageSize,
      updateDatasetUserAccessSettings,
    ],
  )

  const handlePageSizeChange = useCallback((nextPageSize: number) => {
    setCurrentPage(1)
    setPageSize(nextPageSize)
  }, [])

  const handleRemoveAccessPolicyMemberBinding = useCallback(
    (accountId: string, accessPolicyId: string) => {
      if (!canAccessConfig) return
      if (automaticIncludeWorkspaceMembers) return

      const shouldReturnToPreviousPage =
        currentPage > 1 &&
        currentPage === datasetUserAccessSettingsPagination?.total_pages &&
        datasetUserAccessSettings.length === 1

      setUpdatingAccountId(accountId)
      removeDatasetAccessPolicyMemberBinding(
        {
          params: { dataset_id: datasetId, policy_id: accessPolicyId },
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
      automaticIncludeWorkspaceMembers,
      canAccessConfig,
      currentPage,
      datasetUserAccessSettings.length,
      datasetId,
      datasetUserAccessSettingsPagination?.total_pages,
      removeDatasetAccessPolicyMemberBinding,
    ],
  )

  const handleBatchRemoveAccessPolicyMemberBindings = useCallback(
    async (removals: AccessPolicyMemberBindingRemoval[]) => {
      if (!canAccessConfig || automaticIncludeWorkspaceMembers) return

      const removedAccountCount = removals.reduce(
        (count, removal) => count + removal.accountIds.length,
        0,
      )
      const shouldReturnToPreviousPage =
        currentPage > 1 &&
        currentPage === datasetUserAccessSettingsPagination?.total_pages &&
        removedAccountCount >= datasetUserAccessSettings.length

      await Promise.all(
        removals.map(({ accessPolicyId, accountIds }) =>
          removeDatasetAccessPolicyMemberBindingAsync({
            params: { dataset_id: datasetId, policy_id: accessPolicyId },
            body: { account_ids: accountIds },
          }),
        ),
      )
      if (shouldReturnToPreviousPage) {
        setCurrentPage((page) => (page === currentPage ? page - 1 : page))
      }
    },
    [
      automaticIncludeWorkspaceMembers,
      canAccessConfig,
      currentPage,
      datasetUserAccessSettings.length,
      datasetId,
      datasetUserAccessSettingsPagination?.total_pages,
      removeDatasetAccessPolicyMemberBindingAsync,
    ],
  )

  if (!canAccessConfig) return <LoadingPlaceholder className="h-full" />

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden bg-background-default-subtle">
      <header className="flex min-h-15.5 shrink-0 flex-col justify-center px-6 py-3">
        <h1 className="system-xl-semibold text-text-primary">
          {t(($) => $['settings.resourceAccess'], { ns: 'navigation' })}
        </h1>
        <p className="mt-0.5 system-sm-regular text-text-tertiary">
          {t(($) => $['accessRule.datasetDescription'], { ns: 'permission' })}
        </p>
      </header>
      <div className="flex min-h-0 w-full max-w-240 flex-1 flex-col px-6 pt-8 pb-10 sm:ps-12.5 sm:pe-20">
        <AccessRulesEditor
          className="min-h-0 w-full flex-1"
          rules={datasetAccessRules}
          userAccessSettings={datasetUserAccessSettings}
          isLoadingRules={isLoadingDatasetAccessRules}
          isLoadingUserAccessSettings={isLoadingDatasetUserAccessSettings || isLoadingEmptyPage}
          automaticIncludeWorkspaceMembers={automaticIncludeWorkspaceMembers}
          automaticIncludeAccessPolicyName={
            datasetResourceWhitelistConfig?.automatic_include_access_policy_name
          }
          isUpdatingAutomaticIncludeWorkspaceMembers={
            isUpdatingDatasetAutomaticIncludeWorkspaceMembers
          }
          existingAccountIds={datasetResourceWhitelist?.account_ids}
          currentPage={datasetUserAccessSettingsPagination?.current_page ?? currentPage}
          pageSize={pageSize}
          totalCount={datasetUserAccessSettingsPagination?.total_count}
          totalPages={datasetUserAccessSettingsPagination?.total_pages ?? 0}
          isChangingPage={isChangingDatasetUserAccessSettingsPage}
          updatingAccountId={updatingAccountId}
          maintainerId={dataset?.maintainer}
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

export default DatasetAccessConfigPage
