import type { DeclaredOutputConfig } from '@dify/contracts/api/console/apps/types.gen'
import type { AgentOutputVariablesProps } from './utils'
import type { AgentOutputEditTarget } from '@/app/components/base/prompt-editor/plugins/agent-output-block/edit-popover-context'
import { PopoverContent } from '@langgenius/dify-ui/popover'
import { useTranslation } from 'react-i18next'
import {
  createAgentOutputConfig,
  replaceAgentOutputName,
} from '@/app/components/base/prompt-editor/plugins/agent-output-block/utils'
import { OutputEditForm } from './edit-form'
import { createDraft } from './utils'

export function TaskOutputEditorContent({
  target,
  session,
  outputs,
  task,
  isOutputDefaultValid,
  reservedNames,
  onClose,
  onSave,
}: {
  target: AgentOutputEditTarget
  session: number
  outputs: DeclaredOutputConfig[]
  task: string
  isOutputDefaultValid?: AgentOutputVariablesProps['isOutputDefaultValid']
  reservedNames?: ReadonlySet<string>
  onClose: () => void
  onSave: (outputs: DeclaredOutputConfig[], task?: string) => void
}) {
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
      <OutputEditForm
        key={`${target.name}:${session}`}
        editingIndex={index >= 0 ? index : undefined}
        existingOutputs={outputs}
        isOutputDefaultValid={isOutputDefaultValid}
        reservedNames={reservedNames}
        state={{ draft: createDraft(output) }}
        onCancel={onClose}
        onConfirm={(nextOutput) => {
          if (index >= 0) {
            onSave(
              outputs.map((output, outputIndex) => (outputIndex === index ? nextOutput : output)),
            )
          } else {
            const nextTask =
              target.name === nextOutput.name
                ? undefined
                : replaceAgentOutputName(task, target.name, nextOutput.name)
            onSave([...outputs, nextOutput], nextTask)
          }
          onClose()
        }}
      />
    </PopoverContent>
  )
}
