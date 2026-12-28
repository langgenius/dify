import type { WorkflowGenerateResponse } from '@dify/contracts/api/console/workflow-generate/types.gen'
import type { CompletionParams, Model } from '@/types/app'
import { isPlainObject, isString } from 'es-toolkit/predicate'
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

type GeneratedWorkflowHistory = {
  versions: WorkflowGenerateResponse[]
  index: number
}

const isGeneratedWorkflowHistory = (stored: unknown): stored is GeneratedWorkflowHistory =>
  isPlainObject(stored) &&
  Array.isArray(stored.versions) &&
  stored.versions.every((version) => isPlainObject(version) && isPlainObject(version.graph)) &&
  typeof stored.index === 'number' &&
  Number.isInteger(stored.index) &&
  stored.index >= 0

export const generatedWorkflowHistoryStorage = createStorageItemFamily((storageKey: string) =>
  createSessionStorageItem(`workflow-gen-${storageKey}-history`, {
    is: isGeneratedWorkflowHistory,
    defaultValue: { versions: [], index: 0 },
  }),
)
