import type { DeclaredOutputConfig } from '@dify/contracts/api/console/apps/types.gen'
import type { AgentV2NodeType } from '../types'
import type { AgentOutputTypeOptionValue } from '@/app/components/base/prompt-editor/plugins/agent-output-block/utils'
import type { WorkflowNodesMap } from '@/app/components/base/prompt-editor/types'
import type { ValueSelector, Var } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { useBoolean } from 'ahooks'
import { $insertNodes } from 'lexical'
import { useCallback, useId } from 'react'
import { useTranslation } from 'react-i18next'
import PromptEditor from '@/app/components/base/prompt-editor'
import { $createCustomTextNode } from '@/app/components/base/prompt-editor/plugins/custom-text/node'
import { useDocLink } from '@/context/i18n'
import { useWorkflowVariableType } from '../../../hooks/use-workflow-variables'
import { BlockEnum } from '../../../types'
import useAvailableVarList from '../../_base/hooks/use-available-var-list'
import { getAgentTaskVariableError, isAgentTaskOutput } from '../task-variables'

const i18nPrefix = 'nodes.agent'

const taskVariableFilter = {
  // Structured output fields are also checked individually, without their parent selector.
  filterVar: (_variable: Var, selector: ValueSelector) =>
    selector.length === 1 || isAgentTaskOutput(selector),
}

function AgentTaskToolbar({ taskLength, onInsert }: { taskLength: number; onInsert: () => void }) {
  const { t } = useTranslation(['workflow', 'workflowAgent'])
  const [editor] = useLexicalComposerContext()

  const handleInsert = useCallback(() => {
    onInsert()
    editor.focus()
    editor.update(() => {
      $insertNodes([$createCustomTextNode('/')])
    })
  }, [editor, onInsert])

  return (
    <div className="flex h-8 shrink-0 items-center justify-between px-3 text-text-tertiary">
      <div className="flex min-w-0 items-center gap-3">
        <button
          type="button"
          className="flex items-center gap-1 system-xs-medium hover:text-text-secondary focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden"
          onMouseDown={(event) => event.preventDefault()}
          onClick={handleInsert}
        >
          <span aria-hidden className="i-ri-slash-commands-2 size-3.5" />
          {t(($) => $[`${i18nPrefix}.task.insert`], { ns: 'workflowAgent' })}
        </button>
      </div>
      <div className="rounded-sm border border-divider-regular bg-background-default px-1 system-2xs-regular text-text-tertiary">
        {taskLength}
      </div>
    </div>
  )
}

export function AgentTaskField({
  id,
  data,
  readOnly,
  onChange,
  outputs,
  onOutputsChange,
  onEditOutput,
}: {
  id: string
  data: AgentV2NodeType
  readOnly?: boolean
  onChange: (value: string) => void
  outputs: DeclaredOutputConfig[]
  onOutputsChange: (outputs: DeclaredOutputConfig[], prompt?: string) => void
  onEditOutput?: (name: string, outputType: AgentOutputTypeOptionValue) => void
}) {
  const taskLabelId = useId()
  const warningId = useId()

  const { t } = useTranslation(['workflow', 'workflowAgent'])
  const docLink = useDocLink()
  const getVarType = useWorkflowVariableType()
  const { availableVars, availableNodesWithParent } = useAvailableVarList(id, taskVariableFilter)
  const task = data.agent_task || ''
  const taskError = getAgentTaskVariableError(task, t)
  const [isFocus, { setTrue: setFocus, setFalse: setBlur }] = useBoolean(false)

  const workflowNodesMap = availableNodesWithParent.reduce<WorkflowNodesMap>((acc, node) => {
    acc[node.id] = {
      title: node.data.title,
      type: node.data.type,
      width: node.width ?? undefined,
      height: node.height ?? undefined,
      position: node.position,
    }
    if (node.data.type === BlockEnum.Start) {
      acc.sys = {
        title: t(($) => $['blocks.start'], { ns: 'workflow' }),
        type: BlockEnum.Start,
      }
    }
    return acc
  }, {})

  return (
    <Field name="agent_task" className="gap-1 px-4 py-2">
      <div className="flex h-6 items-center gap-1">
        <FieldLabel
          id={taskLabelId}
          className="min-w-0 py-1 system-sm-semibold-uppercase! text-text-secondary"
        >
          {t(($) => $[`${i18nPrefix}.task.label`], { ns: 'workflowAgent' })}
        </FieldLabel>
        <Infotip>
          <InfotipTrigger aria-labelledby={taskLabelId} />
          <InfotipContent aria-labelledby={taskLabelId}>
            {t(($) => $[`${i18nPrefix}.task.tooltip`], { ns: 'workflowAgent' })}{' '}
            <a
              href={docLink('/use-dify/nodes/agent#give-it-a-task')}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-0.5 rounded-sm text-text-accent hover:underline focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden"
            >
              {t(($) => $[`${i18nPrefix}.task.learnMore`], { ns: 'workflowAgent' })}
              <span aria-hidden className="i-ri-external-link-line size-3" />
            </a>
          </InfotipContent>
        </Infotip>
      </div>
      <div
        className={cn(
          'h-80 rounded-[9px]! p-0.5',
          isFocus
            ? 'bg-linear-to-r from-components-input-border-active-prompt-1 to-components-input-border-active-prompt-2'
            : 'bg-transparent',
          readOnly && 'pointer-events-none',
        )}
      >
        <div
          className={cn(
            'flex h-full flex-col rounded-lg',
            isFocus ? 'bg-background-default' : 'bg-components-input-bg-normal',
          )}
        >
          <PromptEditor
            aria-label={t(($) => $[`${i18nPrefix}.task.label`], { ns: 'workflowAgent' })}
            aria-describedby={taskError ? warningId : undefined}
            aria-invalid={!!taskError || undefined}
            wrapperClassName="flex h-full flex-col"
            value={task}
            onChange={onChange}
            editable={!readOnly}
            compact
            className="min-h-0 flex-1 overflow-y-auto px-3 py-2"
            placeholderClassName="px-3 py-2"
            placeholder={t(($) => $[`${i18nPrefix}.task.placeholder`], { ns: 'workflowAgent' })}
            onFocus={setFocus}
            onBlur={setBlur}
            workflowVariableBlock={{
              show: true,
              variables: availableVars,
              getVarType,
              workflowNodesMap,
            }}
            isSupportFileVar
            agentOutputBlock={{
              show: true,
              outputs,
              onChange: onOutputsChange,
              onEdit: onEditOutput,
            }}
          >
            {isFocus && <AgentTaskToolbar taskLength={task.length} onInsert={setFocus} />}
          </PromptEditor>
        </div>
      </div>
      {taskError && (
        <div
          id={warningId}
          role="status"
          className="system-xs-regular wrap-break-word text-text-warning"
        >
          {taskError}
        </div>
      )}
    </Field>
  )
}
