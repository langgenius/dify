import type { DeclaredOutputConfig } from '@dify/contracts/api/console/apps/types.gen'
import type { AgentOutputVariablesProps } from './utils'
import type { AgentOutputEditTarget } from '@/app/components/base/prompt-editor/plugins/agent-output-block/edit-popover-context'
import { PopoverContent } from '@langgenius/dify-ui/popover'
import { useTranslation } from 'react-i18next'
import {
  createAgentOutputConfig,
  replaceAgentOutputName,
} from '@/app/components/base/prompt-editor/plugins/agent-output-block/utils'
import { OutputEditCard } from './edit-card'
import { createDraft } from './utils'

export type TaskOutputEdit = (
  outputs: DeclaredOutputConfig[],
  task: string,
) => { outputs: DeclaredOutputConfig[]; task?: string }

export type TaskOutputEditorOptions = {
  isOutputDefaultValid?: AgentOutputVariablesProps['isOutputDefaultValid']
  reservedNames?: ReadonlySet<string>
  onOpen?: () => void
  onSave: (edit: TaskOutputEdit) => void
}

export function TaskOutputEditorContent({
  target,
  outputs,
  isOutputDefaultValid,
  reservedNames,
  onCancel,
  onSave,
}: {
  target: AgentOutputEditTarget
  outputs: DeclaredOutputConfig[]
  onCancel: () => void
} & Pick<TaskOutputEditorOptions, 'isOutputDefaultValid' | 'reservedNames' | 'onSave'>) {
  const { t } = useTranslation(['workflowAgent'])
  const index = outputs.findIndex((output) => output.name === target.name)
  const output = outputs[index] ?? createAgentOutputConfig(target.name, target.outputType)

  return (
    <PopoverContent
      aria-label={t(($) => $['nodes.agent.outputVars.editorLabel'])}
      className="w-100 max-w-[calc(100vw-2rem)]"
      side="inline-start"
      align="start"
    >
      <OutputEditCard
        key={target.name}
        embedded
        editingIndex={index >= 0 ? index : undefined}
        existingOutputs={outputs}
        isOutputDefaultValid={isOutputDefaultValid}
        reservedNames={reservedNames}
        state={{ draft: createDraft(output) }}
        onCancel={onCancel}
        onConfirm={(nextOutput) => {
          onSave((currentOutputs, currentTask) => {
            const currentIndex = currentOutputs.findIndex(({ name }) => name === target.name)
            const task =
              target.name === nextOutput.name
                ? currentTask
                : replaceAgentOutputName(currentTask, target.name, nextOutput.name)
            return {
              outputs:
                currentIndex >= 0
                  ? currentOutputs.map((output, index) =>
                      index === currentIndex ? nextOutput : output,
                    )
                  : [...currentOutputs, nextOutput],
              task: task === currentTask ? undefined : task,
            }
          })
        }}
      />
    </PopoverContent>
  )
}
