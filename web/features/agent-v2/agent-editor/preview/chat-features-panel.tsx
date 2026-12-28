import type {
  AgentSoulAppFeaturesConfig,
  FileTransferMethod,
  FileType,
} from '@dify/contracts/api/console/agent/types.gen'
import type { Features } from '@/app/components/base/features/types'
import type { DefaultModel } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { useQueryState } from 'nuqs'
import { useTranslation } from 'react-i18next'
import { VoiceFeatureItems } from '@/app/components/app/voice-feature-items'
import { FeaturesProvider } from '@/app/components/base/features/context'
import { useFeaturesStore } from '@/app/components/base/features/hooks'
import NewFeaturePanel from '@/app/components/base/features/new-feature-panel'
import {
  pricingQueryParamName,
  pricingQueryParser,
} from '@/app/components/billing/pricing/query-params'
import {
  useAppFeatures,
  useSetAppFeatures,
} from '@/features/agent-v2/agent-composer/store-modules/app-features'
import { Resolution, TransferMethod } from '@/types/app'
import { AgentVisionSettings } from './agent-vision-settings'

type AgentChatFeaturesPanelProps = {
  appFeatures?: AgentSoulAppFeaturesConfig
  model?: DefaultModel
  disabled?: boolean
  show: boolean
  onClose: () => void
}

const defaultFeatureState: Features = {
  moreLikeThis: { enabled: false },
  opening: { enabled: false },
  suggested: { enabled: false },
  text2speech: { enabled: false },
  speech2text: { enabled: false },
  citation: { enabled: false },
  showThoughts: { enabled: false },
  moderation: { enabled: false },
  file: {
    enabled: false,
    image: {
      enabled: false,
      detail: Resolution.high,
      number_limits: 3,
      transfer_methods: [TransferMethod.local_file, TransferMethod.remote_url],
    },
  },
  annotationReply: { enabled: false },
}

const agentFileTypes = new Set<string>(['audio', 'custom', 'document', 'image', 'video'])
const agentFileTransferMethods = new Set<string>([
  'datasource_file',
  'local_file',
  'remote_url',
  'tool_file',
])

function isAgentFileType(value: string): value is FileType {
  return agentFileTypes.has(value)
}

function isAgentFileTransferMethod(value: string): value is FileTransferMethod {
  return agentFileTransferMethods.has(value)
}

function toAgentFileTransferMethods(values?: readonly string[]): FileTransferMethod[] | undefined {
  return values?.filter(isAgentFileTransferMethod)
}

function toAgentFileUploadFeatureConfig(
  file: Features['file'],
): AgentSoulAppFeaturesConfig['file_upload'] {
  if (!file) return undefined

  const { allowed_file_types, allowed_file_upload_methods } = file
  const fileUpload: Record<string, unknown> = { ...file }
  delete fileUpload.allowed_file_types
  delete fileUpload.allowed_file_upload_methods

  return {
    ...fileUpload,
    ...(allowed_file_types
      ? { allowed_file_types: allowed_file_types.filter(isAgentFileType) }
      : {}),
    ...(allowed_file_upload_methods
      ? { allowed_file_upload_methods: toAgentFileTransferMethods(allowed_file_upload_methods) }
      : {}),
  }
}

function toPanelFeatures(appFeatures?: AgentSoulAppFeaturesConfig): Features {
  return {
    ...defaultFeatureState,
    opening: {
      enabled: !!(appFeatures?.opening_statement || appFeatures?.suggested_questions?.length),
      opening_statement: appFeatures?.opening_statement ?? '',
      suggested_questions: appFeatures?.suggested_questions ?? [],
    },
    suggested:
      (appFeatures?.suggested_questions_after_answer as Features['suggested'] | undefined) ??
      defaultFeatureState.suggested,
    text2speech:
      (appFeatures?.text_to_speech as Features['text2speech'] | undefined) ??
      defaultFeatureState.text2speech,
    speech2text: appFeatures?.speech_to_text ?? defaultFeatureState.speech2text,
    citation: appFeatures?.retriever_resource ?? defaultFeatureState.citation,
    showThoughts: appFeatures?.show_thoughts ?? defaultFeatureState.showThoughts,
    moderation:
      (appFeatures?.sensitive_word_avoidance as Features['moderation'] | undefined) ??
      defaultFeatureState.moderation,
    file: appFeatures?.file_upload ?? defaultFeatureState.file,
    annotationReply:
      (appFeatures?.annotation_reply as Features['annotationReply'] | undefined) ??
      defaultFeatureState.annotationReply,
  }
}

function toAppFeatures(
  features: Features,
  appFeatures?: AgentSoulAppFeaturesConfig,
): AgentSoulAppFeaturesConfig {
  return {
    ...appFeatures,
    opening_statement: features.opening?.enabled ? (features.opening.opening_statement ?? '') : '',
    suggested_questions: features.opening?.enabled
      ? (features.opening.suggested_questions ?? [])
      : [],
    suggested_questions_after_answer:
      features.suggested as AgentSoulAppFeaturesConfig['suggested_questions_after_answer'],
    text_to_speech: features.text2speech,
    speech_to_text: features.speech2text,
    retriever_resource: features.citation,
    show_thoughts: features.showThoughts,
    file_upload: toAgentFileUploadFeatureConfig(features.file),
  }
}

function AgentChatFeaturesPanelContent({
  appFeatures,
  model,
  disabled,
  show,
  onClose,
}: AgentChatFeaturesPanelProps) {
  const { t } = useTranslation(['agentV2'])
  const featuresStore = useFeaturesStore()
  const setAppFeatures = useSetAppFeatures()
  const handleChange = () => {
    if (disabled) return

    const features = featuresStore?.getState().features
    if (!features) return

    setAppFeatures((currentAppFeatures) =>
      toAppFeatures(features, currentAppFeatures ?? appFeatures),
    )
  }

  return (
    <NewFeaturePanel
      show={show}
      isChatMode
      disabled={!!disabled}
      inWorkflow={false}
      showThoughtsToggle
      voiceFeatureItems={
        <VoiceFeatureItems
          isChatMode
          inWorkflow={false}
          disabled={!!disabled}
          onChange={handleChange}
        />
      }
      fileUploadExtra={
        <AgentVisionSettings model={model} disabled={!!disabled} onChange={handleChange} />
      }
      showModeration={false}
      showAnnotationReply={false}
      title={t(($) => $['agentDetail.configure.chatFeatures.title'])}
      description={t(($) => $['agentDetail.configure.chatFeatures.description'])}
      onChange={handleChange}
      onClose={onClose}
    />
  )
}

export function AgentChatFeaturesPanel({
  appFeatures: snapshotAppFeatures,
  ...props
}: AgentChatFeaturesPanelProps) {
  const draftAppFeatures = useAppFeatures()
  const appFeatures = props.disabled ? snapshotAppFeatures : draftAppFeatures
  const features = toPanelFeatures(appFeatures)
  const [pricing] = useQueryState(pricingQueryParamName, pricingQueryParser)
  // Keep transient feature switches while editing, including an empty opener
  // that has been enabled but has not had its statement saved yet.
  const featuresKey = props.disabled ? JSON.stringify(appFeatures ?? {}) : 'draft'

  return (
    <FeaturesProvider key={featuresKey} features={features}>
      <AgentChatFeaturesPanelContent
        appFeatures={appFeatures}
        {...props}
        show={props.show && pricing !== 'open'}
      />
    </FeaturesProvider>
  )
}
