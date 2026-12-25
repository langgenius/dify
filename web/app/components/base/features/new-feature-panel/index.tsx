import type { OnFeaturesChange } from '@/app/components/base/features/types'
import type { InputVar } from '@/app/components/workflow/types'
import type { PromptVariable } from '@/models/debug'
import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useQueryState } from 'nuqs'
import { useTranslation } from 'react-i18next'
import {
  pricingQueryParamName,
  pricingQueryParser,
} from '@/app/components/billing/pricing/query-params'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { useDefaultModel } from '@/app/components/header/account-setting/model-provider-page/hooks'
import AnnotationReply from './annotation-reply'
import Citation from './citation'
import ConversationOpener from './conversation-opener'
import FileUpload from './file-upload'
import { FollowUp } from './follow-up'
import ImageUpload from './image-upload'
import Moderation from './moderation'
import MoreLikeThis from './more-like-this'
import ShowThoughts from './show-thoughts'
import SpeechToText from './speech-to-text'
import TextToSpeech from './text-to-speech'

type Props = {
  show: boolean
  isChatMode: boolean
  disabled: boolean
  onChange?: OnFeaturesChange
  onClose: () => void
  inWorkflow?: boolean
  showFileUpload?: boolean
  fileUploadExtra?: ReactNode
  showThoughtsToggle?: boolean
  showModeration?: boolean
  showAnnotationReply?: boolean
  promptVariables?: PromptVariable[]
  workflowVariables?: InputVar[]
  onAutoAddPromptVariable?: (variable: PromptVariable[]) => void
  title?: string
  description?: string
}

type VoiceFeatureItemsProps = {
  isChatMode: boolean
  inWorkflow: boolean
  disabled: boolean
  onChange?: OnFeaturesChange
}

const VoiceFeatureItems = ({
  isChatMode,
  inWorkflow,
  disabled,
  onChange,
}: VoiceFeatureItemsProps) => {
  const { data: speech2textDefaultModel } = useDefaultModel(ModelTypeEnum.speech2text)
  const { data: text2speechDefaultModel } = useDefaultModel(ModelTypeEnum.tts)

  return (
    <>
      {text2speechDefaultModel && (isChatMode || !inWorkflow) && (
        <TextToSpeech disabled={disabled} onChange={onChange} />
      )}
      {isChatMode && speech2textDefaultModel && (
        <SpeechToText disabled={disabled} onChange={onChange} />
      )}
    </>
  )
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
  showThoughtsToggle = false,
  showModeration = true,
  showAnnotationReply = true,
  promptVariables,
  workflowVariables,
  onAutoAddPromptVariable,
  title,
  description,
}: Props) => {
  const [pricing] = useQueryState(pricingQueryParamName, pricingQueryParser)
  const { t } = useTranslation(['common', 'workflow'])

  return (
    <Sheet
      open={show && pricing !== 'open'}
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
          <VoiceFeatureItems
            isChatMode={isChatMode}
            inWorkflow={inWorkflow}
            disabled={disabled}
            onChange={onChange}
          />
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
