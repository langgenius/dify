import type { AccessControlTemplateLanguage } from '@/i18n/language'
import type { RemoveResourceAccessPolicyMemberBindingsRequest } from '@/models/access-control'
import { useMutation, useQuery } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { normalizeDatasetAccessMatrix, normalizeDatasetUserAccessPolicies } from './normalizers'

const datasetRbacContract = consoleQuery.workspaces.current.rbac.datasets.byDatasetId

type DatasetAccessConfigQueryOptions = {
  enabled?: boolean
}

export const useDatasetAccessRules = (
  datasetId: string,
  language: AccessControlTemplateLanguage,
  options?: DatasetAccessConfigQueryOptions,
) => {
  return useQuery(
    datasetRbacContract.accessPolicy.get.queryOptions({
      input: {
        params: {
          dataset_id: datasetId,
        },
        query: {
          language,
        },
      },
      enabled: options?.enabled ?? true,
      select: normalizeDatasetAccessMatrix,
    }),
  )
}

export const useDatasetUserAccessSettings = (
  datasetId: string,
  language: AccessControlTemplateLanguage,
  page: number,
  pageSize: number,
  options?: DatasetAccessConfigQueryOptions,
) => {
  return useQuery(
    datasetRbacContract.userAccessPolicies.get.queryOptions({
      input: {
        params: {
          dataset_id: datasetId,
        },
        query: {
          language,
          limit: pageSize,
          page,
          reverse: false,
        },
      },
      enabled: options?.enabled ?? true,
      // Another knowledge base's members must not show while this one's first page loads.
      placeholderData: keepPreviousDataForKey(
        datasetRbacContract.userAccessPolicies.get.key({
          input: { params: { dataset_id: datasetId } },
          type: 'query',
        }),
      ),
      select: normalizeDatasetUserAccessPolicies,
    }),
  )
}

export const useDatasetResourceWhitelist = (
  datasetId: string,
  options?: DatasetAccessConfigQueryOptions,
) => {
  return useQuery(
    datasetRbacContract.whitelist.get.queryOptions({
      input: {
        params: {
          dataset_id: datasetId,
        },
      },
      enabled: options?.enabled ?? true,
    }),
  )
}

export const useDatasetResourceWhitelistConfig = (
  datasetId: string,
  options?: DatasetAccessConfigQueryOptions,
) => {
  return useQuery(
    datasetRbacContract.whitelistConfig.get.queryOptions({
      input: {
        params: {
          dataset_id: datasetId,
        },
      },
      enabled: options?.enabled ?? true,
    }),
  )
}

export const useUpdateDatasetUserAccessSettings = () => {
  return useMutation(
    datasetRbacContract.users.byTargetAccountId.accessPolicies.put.mutationOptions(),
  )
}

/**
 * Removes members from several permission sets as one action. Each removal runs through the
 * generated mutation, so its policy refreshes the knowledge base's access settings.
 */
export const useRemoveDatasetAccessPolicyMemberBindings = (datasetId: string) => {
  const { mutateAsync: removeMemberBindings } = useMutation(
    datasetRbacContract.accessPolicies.byPolicyId.memberBindings.delete.mutationOptions(),
  )

  return useMutation({
    mutationFn: (removals: RemoveResourceAccessPolicyMemberBindingsRequest[]) =>
      Promise.all(
        removals.map((removal) =>
          removeMemberBindings({
            params: {
              dataset_id: datasetId,
              policy_id: removal.accessPolicyId,
            },
            body: {
              account_ids: removal.accountIds,
            },
          }),
        ),
      ),
  })
}

export const useUpdateDatasetAutomaticIncludeWorkspaceMembers = () => {
  return useMutation(datasetRbacContract.whitelist.put.mutationOptions())
}
