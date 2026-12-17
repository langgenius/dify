import type { ChatProps } from '@/app/components/base/chat/chat'
import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { getCountQuota, isQuotaReached } from '@/app/components/billing/quota'
import { consoleQuery } from '@/service/console'
import EditAnnotationDialog from './edit-annotation-modal'

export function useAnnotationQuotaReached() {
  const { data } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: ({ annotation_quota_limit }) => isQuotaReached(getCountQuota(annotation_quota_limit)),
    }),
  )
  return data === true
}

export function useChatAnnotationControls() {
  const quotaReached = useAnnotationQuotaReached()
  return useMemo<NonNullable<ChatProps['annotationControls']>>(
    () => ({ canCreate: !quotaReached, EditAnnotation: EditAnnotationDialog }),
    [quotaReached],
  )
}
