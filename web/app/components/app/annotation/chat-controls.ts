import type { ChatProps } from '@/app/components/base/chat/chat'
import { subscriptionDowngradePreview } from '@/features/subscription-downgrade/preview-config'
import EditAnnotationDialog from './edit-annotation-modal'

export const chatAnnotationControls = {
  // TODO(subscription-downgrade-preview): Use the real annotation quota once available.
  canCreate: !(
    subscriptionDowngradePreview.enabled && subscriptionDowngradePreview.hideAnnotationCreation
  ),
  EditAnnotation: EditAnnotationDialog,
} satisfies NonNullable<ChatProps['annotationControls']>
