import type { GetAppsByAppIdWorkflowCommentsMentionUsersResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import type { UserProfile } from '../types'
import { consoleQueryKey } from '@/test/console/operation-hooks'

/** Seeds the app's mentionable users the way the comment surfaces read them. */
export const seedMentionableUsers = (
  queryClient: QueryClient,
  users: UserProfile[],
  appId = 'app-1',
) =>
  queryClient.setQueryData(
    consoleQueryKey('apps.byAppId.workflow.comments.mentionUsers.get', {
      params: { app_id: appId },
    }),
    { users } as unknown as GetAppsByAppIdWorkflowCommentsMentionUsersResponse,
  )
