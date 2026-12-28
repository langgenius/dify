import type { ComponentProps, ReactNode } from 'react'
import type { OnFeaturesChange } from '@/app/components/base/features/types'
import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useTranslation } from 'react-i18next'
import AnnotationReply from './annotation-reply'
import Citation from './citation'
import ConversationOpener from './conversation-opener'
import FileUpload from './file-upload'
import { FollowUp } from './follow-up'
import ImageUpload from './image-upload'
import Moderation from './moderation'
import MoreLikeThis from './more-like-this'
import ShowThoughts from './show-thoughts'

type Props = {
  show: boolean
  isChatMode: boolean
  disabled: boolean
  onChange?: OnFeaturesChange
  onClose: () => void
  inWorkflow?: boolean
  showFileUpload?: boolean
  fileUploadExtra?: ReactNode
  voiceFeatureItems?: ReactNode
  showThoughtsToggle?: boolean
  showModeration?: boolean
  showAnnotationReply?: boolean
  promptVariables?: ComponentProps<typeof ConversationOpener>['promptVariables']
  workflowVariables?: ComponentProps<typeof ConversationOpener>['workflowVariables']
  onAutoAddPromptVariable?: ComponentProps<typeof ConversationOpener>['onAutoAddPromptVariable']
  title?: string
  description?: string
}

const NewFeaturePanel = ({
  show,
  isChatMode,
  disabled,
  onChange,
  onClose,
  inWorkflow = true,
  showFileUpload = true,
  fileUploadExtra,
  voiceFeatureItems,
  showThoughtsToggle = false,
  showModeration = true,
  showAnnotationReply = true,
  promptVariables,
  workflowVariables,
  onAutoAddPromptVariable,
  title,
  description,
}: Props) => {
  const { t } = useTranslation(['common', 'workflow'])

  return (
    <Sheet
      open={show}
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      <SheetContent className="w-105">
        <SheetHeader>
          <SheetTitle>{title ?? t(($) => $['common.features'], { ns: 'workflow' })}</SheetTitle>
          <SheetDescription>
            {description ?? t(($) => $['common.featuresDescription'], { ns: 'workflow' })}
          </SheetDescription>
          <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
        </SheetHeader>
        <SheetBody>
          {!isChatMode && !inWorkflow && <MoreLikeThis disabled={disabled} onChange={onChange} />}
          {isChatMode && (
            <ConversationOpener
              disabled={disabled}
              onChange={onChange}
              promptVariables={promptVariables}
              workflowVariables={workflowVariables}
              onAutoAddPromptVariable={onAutoAddPromptVariable}
            />
          )}
          {isChatMode && <FollowUp disabled={disabled} onChange={onChange} />}
          {voiceFeatureItems}
          {showFileUpload && isChatMode && <FileUpload disabled={disabled} onChange={onChange} />}
          {showFileUpload && isChatMode && fileUploadExtra}
          {showFileUpload && !isChatMode && <ImageUpload disabled={disabled} onChange={onChange} />}
          {isChatMode && <Citation disabled={disabled} onChange={onChange} />}
          {isChatMode && showThoughtsToggle && (
            <ShowThoughts disabled={disabled} onChange={onChange} />
          )}
          {showModeration && (isChatMode || !inWorkflow) && (
            <Moderation disabled={disabled} onChange={onChange} />
          )}
          {showAnnotationReply && !inWorkflow && isChatMode && (
            <AnnotationReply disabled={disabled} onChange={onChange} />
          )}
        </SheetBody>
      </SheetContent>
    </Sheet>
  )
}

export default NewFeaturePanel
