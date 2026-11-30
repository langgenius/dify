import type { DeclaredOutputConfig } from '@dify/contracts/api/console/apps/types.gen'
import type { WorkflowNodesMap } from '@/app/components/base/prompt-editor/types'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { useQuery } from '@tanstack/react-query'
import { $insertNodes } from 'lexical'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import PromptEditor from '@/app/components/base/prompt-editor'
import { $createCustomTextNode } from '@/app/components/base/prompt-editor/plugins/custom-text/node'
import { useWorkflowVariableType } from '@/app/components/workflow/hooks/use-workflow-variables'
import useAvailableVarList from '@/app/components/workflow/nodes/_base/hooks/use-available-var-list'
import { consoleQuery } from '@/service/console'
import {
  getExternalAgentTaskVariableIssues,
  isExternalAgentTaskVariableSupported,
  resolveExternalAgentTaskVariable,
} from './task-variables'

function TaskToolbar({ value }: { value: string }) {
  const { t } = useTranslation(['workflowAgent', 'agentRoster'])
  const [editor] = useLexicalComposerContext()
  return (
    <div className="flex h-8 shrink-0 items-center justify-between px-3">
      <button
        type="button"
        className="invisible flex items-center gap-1 rounded-sm system-xs-medium text-text-tertiary group-focus-within/task:visible focus-visible:outline-2 focus-visible:outline-state-accent-solid"
        onMouseDown={(event) => event.preventDefault()}
        onClick={() => {
          editor.focus()
          editor.update(() => $insertNodes([$createCustomTextNode('/')]))
        }}
      >
        <span aria-hidden className="i-ri-slash-commands-2 size-3.5" />
        {t(($) => $['nodes.agent.task.insert'], { ns: 'workflowAgent' })}
      </button>
      <span className="rounded-[5px] border border-divider-deep px-1 system-2xs-medium text-text-tertiary">
        {t(($) => $['external.workflow.task.characterCount'], {
          ns: 'agentRoster',
          count: value.length,
        })}
      </span>
    </div>
  )
}

export function ExternalAgentTaskField({
  id,
  inputModes,
  readOnly,
  value,
  outputs,
  onChange,
  onOutputsChange,
}: {
  id: string
  inputModes?: readonly string[]
  readOnly: boolean
  value: string
  outputs: DeclaredOutputConfig[]
  onChange: (value: string) => void
  onOutputsChange: (outputs: DeclaredOutputConfig[], task?: string) => void
}) {
  const { t } = useTranslation(['workflowAgent', 'agentRoster'])
  const labelId = useId()
  const warningId = useId()
  const { data: capabilities } = useQuery(
    consoleQuery.externalAgents.capabilities.get.queryOptions(),
  )
  const fileModes = capabilities?.input_file_modes
  const { availableVars, availableNodesWithParent } = useAvailableVarList(id)
  const { availableVars: selectableVariables } = useAvailableVarList(id, {
    filterVar: (variable) =>
      !inputModes ||
      !fileModes ||
      isExternalAgentTaskVariableSupported(inputModes, variable, fileModes),
  })
  const issues =
    inputModes && fileModes
      ? getExternalAgentTaskVariableIssues(inputModes, value, availableVars, fileModes)
      : []
  const getWarning = (selector: string[]) => {
    const variable = resolveExternalAgentTaskVariable(selector, availableVars)
    if (
      !inputModes ||
      !fileModes ||
      !variable ||
      isExternalAgentTaskVariableSupported(inputModes, variable, fileModes)
    )
      return undefined
    return t(($) => $['external.workflow.task.unsupportedType'], {
      ns: 'agentRoster',
      variable: selector.slice(1).join('.'),
      type: variable.type,
    })
  }
  const getWorkflowVarType = useWorkflowVariableType()
  const workflowNodesMap: WorkflowNodesMap = {}
  for (const node of availableNodesWithParent)
    workflowNodesMap[node.id] = {
      title: node.data.title,
      type: node.data.type,
      width: node.width ?? undefined,
      height: node.height ?? undefined,
      position: node.position,
    }
  return (
    <Field name="agent_task" className="gap-1 px-4 py-2">
      <div className="flex h-6 items-center gap-1">
        <FieldLabel id={labelId} className="system-sm-semibold-uppercase! text-text-secondary">
          {t(($) => $['nodes.agent.task.label'])}
        </FieldLabel>
        <Infotip>
          <InfotipTrigger aria-labelledby={labelId} />
          <InfotipContent aria-labelledby={labelId}>
            {t(($) => $['nodes.agent.task.tooltip'])}
          </InfotipContent>
        </Infotip>
      </div>
      <div className="group/task h-30 rounded-[10px] bg-transparent p-0.5 focus-within:bg-linear-to-r focus-within:from-components-input-border-active-prompt-1 focus-within:to-components-input-border-active-prompt-2">
        <div className="flex h-full flex-col rounded-lg bg-components-input-bg-normal group-focus-within/task:bg-background-default">
          <PromptEditor
            aria-labelledby={labelId}
            aria-describedby={issues.length ? warningId : undefined}
            aria-invalid={issues.length > 0 || undefined}
            wrapperClassName="flex h-full flex-col"
            className="min-h-0 flex-1 overflow-y-auto px-3 py-2"
            placeholderClassName="px-3 py-2"
            placeholder={t(($) => $['nodes.agent.task.placeholder'])}
            value={value}
            onChange={onChange}
            compact
            editable={!readOnly}
            workflowVariableBlock={{
              show: true,
              variables: availableVars,
              selectableVariables,
              filterVar: (_variable, selector) => {
                if (!inputModes || !fileModes) return true
                const variable = resolveExternalAgentTaskVariable(selector, availableVars)
                return (
                  !!variable &&
                  isExternalAgentTaskVariableSupported(inputModes, variable, fileModes)
                )
              },
              getWarning,
              workflowNodesMap,
              getVarType: getWorkflowVarType,
            }}
            isSupportFileVar
            agentOutputBlock={{ show: true, outputs, onChange: onOutputsChange }}
          >
            <TaskToolbar value={value} />
          </PromptEditor>
        </div>
      </div>
      <div
        id={warningId}
        role="status"
        className="space-y-1 system-xs-regular wrap-break-word text-text-warning empty:absolute"
      >
        {issues.map((issue) => (
          <p key={issue.selector.join('.')}>{getWarning(issue.selector)}</p>
        ))}
      </div>
    </Field>
  )
}
