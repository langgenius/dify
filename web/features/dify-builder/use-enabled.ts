import { useQuery } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'

export function useDifyBuilderAvailability() {
  const { data, isPending } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => features.dify_builder_enabled === true,
    }),
  )
  return {
    enabled: data === true,
    isPending: isPending && data === undefined,
  }
}

export function useDifyBuilderEnabled() {
  return useDifyBuilderAvailability().enabled
}
