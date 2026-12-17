'use client'

import type { ReactNode } from 'react'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import {
  isWorkspaceUnavailable,
  userProfileQueryOptions,
  WORKSPACE_UNAVAILABLE_PATH,
} from '@/features/account-profile/client'
import { useRouter } from '@/next/navigation'
import { subscribeToWorkspaceAccessRejection } from '@/service/console/browser'

export function ConsoleWorkspaceBoundary({ children }: { children: ReactNode }) {
  const router = useRouter()
  const { data: unavailable, refetch } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: ({ profile }) => isWorkspaceUnavailable(profile),
  })

  useEffect(() => {
    if (unavailable) return
    let checkingProfile = false
    return subscribeToWorkspaceAccessRejection(() => {
      if (checkingProfile) return
      checkingProfile = true
      // A rejection can also refer to a different workspace, so verify the current seat.
      void refetch().finally(() => {
        checkingProfile = false
      })
    })
  }, [refetch, unavailable])

  useEffect(() => {
    if (unavailable) router.replace(WORKSPACE_UNAVAILABLE_PATH)
  }, [router, unavailable])

  return unavailable ? null : children
}
