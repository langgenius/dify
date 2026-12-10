import type { ComponentProps } from 'react'
import type { SessionModel } from '../types'
import type { useDifyBuilderModel } from './use-model'
import { Button } from '@langgenius/dify-ui/button'
import { isEqual } from 'es-toolkit/predicate'
import { useAtomValue, useSetAtom } from 'jotai'
import { Suspense, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import ModelParameterModal from '@/app/components/header/account-setting/model-provider-page/model-parameter-modal'
import { useDifyBuilderLocale } from '../i18n/use-builder-locale'
import { difyBuilderModelReadonlyAtom, difyBuilderSelectModelAtom } from '../state'

type DifyBuilderModelSelectorProps = Pick<
  ReturnType<typeof useDifyBuilderModel>,
  'modelList' | 'selection'
>

type ModelSelectorTriggerProps = ComponentProps<'button'> & {
  selection: DifyBuilderModelSelectorProps['selection']
  suspended?: boolean
  readonly: boolean
}

const ModelSelectorTrigger = ({
  selection,
  suspended = false,
  readonly,
  ...props
}: ModelSelectorTriggerProps) => {
  const locale = useDifyBuilderLocale()
  const { t: accountT } = useTranslation(['modelProvider'], { useSuspense: false })
  const { t: localeT, ready } = useTranslation(['modelProvider'], {
    lng: locale,
    useSuspense: false,
  })
  const t = ready ? localeT : accountT

  return (
    <Button
      {...props}
      type="button"
      variant="ghost"
      size="small"
      disabled={suspended || readonly}
      focusableWhenDisabled={!suspended}
      className="h-auto min-w-0 gap-0.5 p-1 system-xs-regular text-text-tertiary hover:bg-state-base-hover"
    >
      <span className="max-w-36 truncate">
        {selection?.name || t(($) => $['modelProvider.model'], { ns: 'modelProvider' })}
      </span>
      <span aria-hidden className="i-ri-arrow-down-s-line size-3.5 shrink-0 text-text-tertiary" />
    </Button>
  )
}

const DifyBuilderModelSelector = ({ selection, modelList }: DifyBuilderModelSelectorProps) => {
  const readonly = useAtomValue(difyBuilderModelReadonlyAtom)
  const selectModel = useSetAtom(difyBuilderSelectModelAtom)
  const [draft, setDraft] = useState<SessionModel | null>(null)
  const applyingRef = useRef(false)
  const model = draft ?? selection

  const applyDraft = async () => {
    if (!draft || applyingRef.current) return
    if (isEqual(draft, selection)) {
      setDraft(null)
      return
    }
    applyingRef.current = true
    try {
      if (await selectModel(draft)) setDraft(null)
    } finally {
      applyingRef.current = false
    }
  }

  return (
    <Suspense
      fallback={<ModelSelectorTrigger selection={selection} suspended readonly={readonly} />}
    >
      <ModelParameterModal
        onClose={() => void applyDraft()}
        provider={model?.provider ?? ''}
        modelId={model?.name ?? ''}
        completionParams={model?.completion_params ?? {}}
        modelList={modelList}
        popupClassName="w-85! max-w-85!"
        side="top"
        align="start"
        isAdvancedMode
        isInWorkflow
        readonly={readonly}
        modelSelectorReadonly={readonly}
        setModel={({ provider, modelId, mode }) => {
          const completionParams =
            model?.provider === provider && model.name === modelId
              ? (model.completion_params ?? {})
              : {}
          setDraft({
            provider,
            name: modelId,
            mode: mode ?? '',
            completion_params: completionParams,
          })
        }}
        onCompletionParamsChange={(completionParams) => {
          if (!model) return
          setDraft({ ...model, completion_params: completionParams })
        }}
        hideDebugWithMultipleModel
        debugWithMultipleModel={false}
        trigger={<ModelSelectorTrigger selection={selection} readonly={readonly} />}
      />
    </Suspense>
  )
}

export default DifyBuilderModelSelector
