import type { WorkflowGenerateResponse } from '@dify/contracts/api/console/workflow-generate/types.gen'
import type { WorkflowGeneratorMode } from './types'
import type { CompletionParams, Model } from '@/types/app'
import { isNumber, isPlainObject, isString } from 'es-toolkit/predicate'
import { isStoredModel } from '@/app/components/app/configuration/config/auto-gen-model-storage'
import { ModelModeType } from '@/types/app'
import {
  createLocalStorageItem,
  createSessionStorageItem,
  createStorageItemFamily,
} from '@/utils/storage'

const EMPTY_WORKFLOW_GENERATOR_MODEL: Model = {
  name: '',
  provider: '',
  mode: ModelModeType.chat,
  completion_params: {} as CompletionParams,
}

export const workflowGeneratorModelStorage = createLocalStorageItem('workflow-gen-model', {
  is: isStoredModel,
  defaultValue: EMPTY_WORKFLOW_GENERATOR_MODEL,
})

// Last instruction the user generated from, persisted across opens so reopening
// the generator resumes where they left off instead of a blank box (the palette's
// inline-captured instruction still takes precedence over this).
export const workflowGeneratorLastInstructionStorage = createLocalStorageItem(
  'workflow-gen-last-instruction',
  { is: isString, defaultValue: '' },
)

// Cached AI suggestions keyed per mode so Workflow / Chatflow don't clobber each
// other and reopening with the same mode skips the refetch.
export const workflowGeneratorSuggestionsStorage = createStorageItemFamily(
  (mode: WorkflowGeneratorMode) =>
    createSessionStorageItem(`workflow-gen-suggestions-${mode}`, {
      is: (stored): stored is string[] => Array.isArray(stored) && stored.every(isString),
      defaultValue: [],
    }),
)

const isGeneratedWorkflowList = (stored: unknown): stored is WorkflowGenerateResponse[] =>
  Array.isArray(stored) &&
  stored.every((version) => isPlainObject(version) && isPlainObject(version.graph))

export const generatedVersionsStorage = createStorageItemFamily((storageKey: string) =>
  createSessionStorageItem(`workflow-gen-${storageKey}-versions`, {
    is: isGeneratedWorkflowList,
    defaultValue: [],
  }),
)

export const generatedVersionIndexStorage = createStorageItemFamily((storageKey: string) =>
  createSessionStorageItem(`workflow-gen-${storageKey}-version-index`, {
    is: isNumber,
    defaultValue: 0,
  }),
)
