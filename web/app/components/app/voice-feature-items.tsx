import type { OnFeaturesChange } from '@/app/components/base/features/types'
import SpeechToText from '@/app/components/base/features/new-feature-panel/speech-to-text'
import TextToSpeech from '@/app/components/base/features/new-feature-panel/text-to-speech'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { useDefaultModel } from '@/app/components/header/account-setting/model-provider-page/hooks'

type VoiceFeatureItemsProps = {
  isChatMode: boolean
  inWorkflow: boolean
  disabled: boolean
  onChange?: OnFeaturesChange
}

export function VoiceFeatureItems({
  isChatMode,
  inWorkflow,
  disabled,
  onChange,
}: VoiceFeatureItemsProps) {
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
