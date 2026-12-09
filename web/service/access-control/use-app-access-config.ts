import type { AccessControlTemplateLanguage } from '@/i18n/language'
import type { RemoveResourceAccessPolicyMemberBindingsRequest } from '@/models/access-control'
import { useMutation, useQuery } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { normalizeAppAccessMatrix, normalizeAppUserAccessPolicies } from './normalizers'

const appRbacContract = consoleQuery.workspaces.current.rbac.apps.byAppId

export const useAppAccessRules = (appId: string, language: AccessControlTemplateLanguage) => {
  return useQuery(
    appRbacContract.accessPolicy.get.queryOptions({
      input: {
        params: {
          app_id: appId,
        },
        query: {
          language,
        },
      },
      select: normalizeAppAccessMatrix,
    }),
  )
}

export const useAppUserAccessSettings = (
  appId: string,
  language: AccessControlTemplateLanguage,
  page: number,
  pageSize: number,
) => {
  return useQuery(
    appRbacContract.userAccessPolicies.get.queryOptions({
      input: {
        params: {
          app_id: appId,
        },
        query: {
          language,
          limit: pageSize,
          page,
          reverse: false,
        },
      },
      // Another app's members must not show while this app's first page loads.
      placeholderData: keepPreviousDataForKey(
        appRbacContract.userAccessPolicies.get.key({
          input: { params: { app_id: appId } },
          type: 'query',
        }),
      ),
      select: normalizeAppUserAccessPolicies,
    }),
  )
}

export const useAppResourceWhitelist = (appId: string) => {
  return useQuery(
    appRbacContract.whitelist.get.queryOptions({
      input: {
        params: {
          app_id: appId,
        },
      },
    }),
  )
}

export const useAppResourceWhitelistConfig = (appId: string) => {
  return useQuery(
    appRbacContract.whitelistConfig.get.queryOptions({
      input: {
        params: {
          app_id: appId,
        },
      },
    }),
  )
}

export const useUpdateAppUserAccessSettings = () => {
  return useMutation(appRbacContract.users.byTargetAccountId.accessPolicies.put.mutationOptions())
}

/**
 * Removes members from several permission sets as one action. Each removal runs through the
 * generated mutation, so its policy refreshes the app's access settings.
 */
export const useRemoveAppAccessPolicyMemberBindings = (appId: string) => {
  const { mutateAsync: removeMemberBindings } = useMutation(
    appRbacContract.accessPolicies.byPolicyId.memberBindings.delete.mutationOptions(),
  )

  return useMutation({
    mutationFn: (removals: RemoveResourceAccessPolicyMemberBindingsRequest[]) =>
      Promise.all(
        removals.map((removal) =>
          removeMemberBindings({
            params: {
              app_id: appId,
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

export const useUpdateAppAutomaticIncludeWorkspaceMembers = () => {
  return useMutation(appRbacContract.whitelist.put.mutationOptions())
}
