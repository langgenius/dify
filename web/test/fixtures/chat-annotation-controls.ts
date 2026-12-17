import type { ChatProps } from '@/app/components/base/chat/chat'
import EditAnnotationDialog from '@/app/components/app/annotation/edit-annotation-modal'

export const chatAnnotationControlsFixture = {
  canCreate: true,
  EditAnnotation: EditAnnotationDialog,
} satisfies NonNullable<ChatProps['annotationControls']>
