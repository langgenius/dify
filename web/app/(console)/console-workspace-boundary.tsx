import type { ReactNode } from 'react'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { useNavigate } from 'react-router'
import {
  isWorkspaceUnavailable,
  userProfileQueryOptions,
  WORKSPACE_UNAVAILABLE_PATH,
} from '@/features/account-profile/client'
import { subscribeToWorkspaceAccessRejection } from '@/service/console/browser'

export function ConsoleWorkspaceBoundary({ children }: { children: ReactNode }) {
  const navigate = useNavigate()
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
    if (unavailable) void navigate(WORKSPACE_UNAVAILABLE_PATH, { replace: true })
  }, [navigate, unavailable])

  return unavailable ? null : children
}
