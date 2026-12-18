import type { ChatProps } from '@/app/components/base/chat/chat'
import { useQuery } from '@tanstack/react-query'
import { getCountQuota, isQuotaReached } from '@/app/components/billing/quota'
import { consoleQuery } from '@/service/console'
import AddAnswerAnnotationButton from './add-answer-annotation-button'
import EditAnnotationDialog from './edit-annotation-modal'

export function useAnnotationQuotaReached() {
  const { data } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: ({ annotation_quota_limit }) => isQuotaReached(getCountQuota(annotation_quota_limit)),
    }),
  )
  return data === true
}

export const chatAnnotationControls = {
  AddAnnotation: AddAnswerAnnotationButton,
  EditAnnotation: EditAnnotationDialog,
} satisfies NonNullable<ChatProps['annotationControls']>
