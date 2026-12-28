import type { HumanInputTestChannelsResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { QueryClient } from '@tanstack/react-query'
import { consoleQueryKey } from '@/test/console/operation-hooks'

export const createChannelsQueryClient = (
  channels: HumanInputTestChannelsResponse['channels'] = ['email', 'slack'],
) => {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: Infinity },
      mutations: { retry: false },
    },
  })
  queryClient.setQueryData(consoleQueryKey('workspaces.current.humanInput.v2.testChannels.get'), {
    channels,
  } satisfies HumanInputTestChannelsResponse)
  return queryClient
}
