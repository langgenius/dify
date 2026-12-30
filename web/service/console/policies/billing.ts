import type { ConsolePolicies, ConsoleQuery } from './types'

export function billingPolicies(query: ConsoleQuery): ConsolePolicies['billing'] {
  return {
    appRetentionAdjustment: {
      get: {
        queryOptions: {
          staleTime: 0,
          refetchOnWindowFocus: true,
          retry: false,
          meta: { errorToast: false },
        },
      },
      confirm: {
        post: {
          mutationOptions: {
            meta: {
              errorToast: false,
              alsoInvalidate: [
                'apps.get',
                'apps.starred.get',
                'apps.recent.get',
                'apps.byAppId.get',
                'agent.get',
                'agent.byAgentId.get',
                'agent.inviteOptions.get',
                'workspaces.current.tools.workflow.get',
                'features',
              ],
            },
            onSuccess: async (adjustment, _variables, _mutation, { client }) => {
              const queryKey = query.billing.appRetentionAdjustment.get.queryKey()
              await client.cancelQueries({ queryKey, exact: true })
              client.setQueryData(queryKey, adjustment)
            },
          },
        },
      },
    },
  }
}
