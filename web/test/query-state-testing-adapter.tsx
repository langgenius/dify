import type { ComponentProps } from 'react'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { QueryStateProvider } from '@/app/query-state-provider'

export function QueryTestingAdapter({
  children,
  ...props
}: ComponentProps<typeof NuqsTestingAdapter>) {
  return (
    <NuqsTestingAdapter hasMemory {...props}>
      <QueryStateProvider>{children}</QueryStateProvider>
    </NuqsTestingAdapter>
  )
}
