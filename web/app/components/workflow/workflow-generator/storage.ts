import type { WorkflowGeneratorMode } from './types'
import type { CompletionParams, Model } from '@/types/app'
import { createLocalStorageState } from 'foxact/create-local-storage-state'
import { useSessionStorage } from 'foxact/use-session-storage'
import { ModelModeType } from '@/types/app'

export const EMPTY_WORKFLOW_GENERATOR_MODEL: Model = {
  name: '',
  provider: '',
  mode: ModelModeType.chat,
  completion_params: {} as CompletionParams,
}

const EMPTY_WORKFLOW_GENERATOR_SUGGESTIONS: string[] = []

const [useWorkflowGeneratorModel, _useWorkflowGeneratorModelValue, _useSetWorkflowGeneratorModel] =
  createLocalStorageState<Model>('workflow-gen-model', EMPTY_WORKFLOW_GENERATOR_MODEL)

// Last instruction the user generated from, persisted across opens so reopening
// the generator resumes where they left off instead of a blank box (the palette's
// inline-captured instruction still takes precedence over this).
const [
  useWorkflowGeneratorLastInstruction,
  _useWorkflowGeneratorLastInstructionValue,
  _useSetWorkflowGeneratorLastInstruction,
] = createLocalStorageState<string>('workflow-gen-last-instruction', '')

// Cached AI suggestions keyed per mode so Workflow / Chatflow don't clobber each
// other and reopening with the same mode skips the refetch.
const useWorkflowGeneratorSuggestions = (mode: WorkflowGeneratorMode) =>
  useSessionStorage<string[]>(
    `workflow-gen-suggestions-${mode}`,
    EMPTY_WORKFLOW_GENERATOR_SUGGESTIONS,
  )

export {
  useWorkflowGeneratorLastInstruction,
  useWorkflowGeneratorModel,
  useWorkflowGeneratorSuggestions,
}
