import type { PopoverContentProps } from '@langgenius/dify-ui/popover'
import type { MouseEvent as ReactMouseEvent } from 'react'
import type { SchemaRoot } from '../../../types'
import type { FormValue } from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { CompletionParams, Model } from '@/types/app'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useMutation } from '@tanstack/react-query'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useAutoGenModel } from '@/app/components/app/configuration/config/auto-gen-model-storage'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { useModelListAndDefaultModelAndCurrentProviderAndModel } from '@/app/components/header/account-setting/model-provider-page/hooks'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { ModelModeType } from '@/types/app'
import { useMittContext } from '../visual-editor/mitt-context'
import { useVisualEditorStore } from '../visual-editor/store'
import SchemaGeneratorDark from './assets/schema-generator-dark'
import SchemaGeneratorLight from './assets/schema-generator-light'
import GeneratedResult from './generated-result'
import PromptEditor from './prompt-editor'

type JsonSchemaGeneratorProps = Pick<PopoverContentProps, 'alignOffset'> & {
  onApply: (schema: SchemaRoot) => void
}

const GENERATOR_VIEWS = {
  promptEditor: 'promptEditor',
  result: 'result',
} as const

type GeneratorView = (typeof GENERATOR_VIEWS)[keyof typeof GENERATOR_VIEWS]

const createEmptyModel = (): Model => ({
  name: '',
  provider: '',
  mode: ModelModeType.completion,
  completion_params: {} as CompletionParams,
})

export function JsonSchemaGenerator({ onApply, alignOffset }: JsonSchemaGeneratorProps) {
  const { t } = useTranslation(['workflowModels'])
  const [open, setOpen] = useState(false)
  const [view, setView] = useState<GeneratorView>(GENERATOR_VIEWS.promptEditor)
  const [model, setModel] = useAutoGenModel()
  const [instruction, setInstruction] = useState('')
  const [schema, setSchema] = useState<SchemaRoot | null>(null)
  const { defaultModel } = useModelListAndDefaultModelAndCurrentProviderAndModel(
    ModelTypeEnum.textGeneration,
  )
  const resolvedModel = useMemo<Model>(() => {
    if (model) return model

    if (!defaultModel) return createEmptyModel()

    return {
      ...createEmptyModel(),
      name: defaultModel.model,
      provider: defaultModel.provider.provider,
    }
  }, [defaultModel, model])
  const advancedEditing = useVisualEditorStore((state) => state.advancedEditing)
  const isAddingNewField = useVisualEditorStore((state) => state.isAddingNewField)
  const { emit } = useMittContext()

  const handleTrigger = useCallback(
    (e: ReactMouseEvent<HTMLElement, MouseEvent>) => {
      e.stopPropagation()
      if (advancedEditing || isAddingNewField) emit('quitEditing', {})
    },
    [advancedEditing, isAddingNewField, emit],
  )

  const onClose = useCallback(() => {
    setOpen(false)
  }, [])

  const handleModelChange = useCallback(
    (newValue: { modelId: string; provider: string; mode?: string; features?: string[] }) => {
      const newModel = {
        ...resolvedModel,
        provider: newValue.provider,
        name: newValue.modelId,
        mode: newValue.mode as ModelModeType,
      }
      setModel(newModel)
    },
    [resolvedModel, setModel],
  )

  const handleCompletionParamsChange = useCallback(
    (newParams: FormValue) => {
      const newModel = {
        ...resolvedModel,
        completion_params: newParams as CompletionParams,
      }
      setModel(newModel)
    },
    [resolvedModel, setModel],
  )

  const { mutateAsync: generateStructuredOutputRules, isPending: isGenerating } = useMutation(
    consoleQuery.ruleStructuredOutputGenerate.post.mutationOptions(),
  )

  const generateSchema = useCallback(async () => {
    const { output, error } = await generateStructuredOutputRules({
      body: {
        instruction,
        model_config: {
          ...resolvedModel,
          mode: resolvedModel.mode === 'completion' ? 'completion' : 'chat',
        },
      },
    })
    if (error) {
      toast.error(error)
      setSchema(null)
      setView(GENERATOR_VIEWS.promptEditor)
      return
    }
    return output
  }, [generateStructuredOutputRules, instruction, resolvedModel])

  const handleGenerate = useCallback(async () => {
    setView(GENERATOR_VIEWS.result)
    const output = await generateSchema()
    if (output === undefined) return
    setSchema(JSON.parse(output))
  }, [generateSchema])

  const goBackToPromptEditor = () => {
    setView(GENERATOR_VIEWS.promptEditor)
  }

  const handleRegenerate = useCallback(async () => {
    const output = await generateSchema()
    if (output === undefined) return
    setSchema(JSON.parse(output))
  }, [generateSchema])

  const handleApply = () => {
    onApply(schema!)
    setOpen(false)
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        render={
          <button
            type="button"
            aria-label={t(($) => $['nodes.llm.jsonSchema.generateJsonSchema'])}
            onClick={handleTrigger}
            className="flex size-6 items-center justify-center rounded-md p-0.5 hover:bg-state-accent-hover data-popup-open:bg-state-accent-active data-popup-open:hover:bg-state-accent-hover"
          >
            <SchemaGeneratorLight className="dark:hidden" />
            <SchemaGeneratorDark className="not-dark:hidden" />
          </button>
        }
      />
      <PopoverContent
        align="end"
        sideOffset={4}
        alignOffset={alignOffset}
        className="border-none bg-transparent shadow-none"
      >
        {view === GENERATOR_VIEWS.promptEditor && (
          <PromptEditor
            instruction={instruction}
            model={resolvedModel}
            onInstructionChange={setInstruction}
            onCompletionParamsChange={handleCompletionParamsChange}
            onGenerate={() => void handleGenerate()}
            onClose={onClose}
            onModelChange={handleModelChange}
          />
        )}
        {view === GENERATOR_VIEWS.result && (
          <GeneratedResult
            schema={schema!}
            isGenerating={isGenerating}
            onBack={goBackToPromptEditor}
            onRegenerate={() => void handleRegenerate()}
            onApply={handleApply}
            onClose={onClose}
          />
        )}
      </PopoverContent>
    </Popover>
  )
}
