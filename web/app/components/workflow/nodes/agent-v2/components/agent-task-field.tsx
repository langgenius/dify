import type { DeclaredOutputConfig } from '@dify/contracts/api/console/apps/types.gen'
import type { TaskOutputEditorOptions } from './agent-output-variables/task-output-editor'
import type { AgentOutputEditTarget } from '@/app/components/base/prompt-editor/plugins/agent-output-block/edit-popover-context'
import type { WorkflowNodesMap } from '@/app/components/base/prompt-editor/types'
import type { NodeOutPutVar, ValueSelector, Var } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { createPopoverHandle, Popover } from '@langgenius/dify-ui/popover'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { useBoolean } from 'ahooks'
import { isEqual } from 'es-toolkit/predicate'
import { $insertNodes } from 'lexical'
import { useCallback, useEffect, useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import PromptEditor from '@/app/components/base/prompt-editor'
import { AgentOutputEditPopoverContext } from '@/app/components/base/prompt-editor/plugins/agent-output-block/edit-popover-context'
import { $createCustomTextNode } from '@/app/components/base/prompt-editor/plugins/custom-text/node'
import { TextLink } from '@/app/components/base/text-link'
import { useDocLink } from '@/context/i18n'
import { useWorkflowVariableType } from '../../../hooks/use-workflow-variables'
import { BlockEnum } from '../../../types'
import { matchNotSystemVars } from '../../_base/components/variable/utils'
import useAvailableVarList from '../../_base/hooks/use-available-var-list'
import { TaskOutputEditorContent } from './agent-output-variables/task-output-editor'

const i18nPrefix = 'nodes.agent'

type AgentTaskVariableRules = {
  selectableVariables: (variables: NodeOutPutVar[]) => NodeOutPutVar[]
  canSelect: (selector: ValueSelector, variables: NodeOutPutVar[]) => boolean
  getWarning: (selector: ValueSelector, variables: NodeOutPutVar[]) => string | undefined
}

function AgentTaskToolbar({
  taskLength,
  external,
  onInsert,
}: {
  taskLength: number
  external: boolean
  onInsert?: () => void
}) {
  const { t } = useTranslation(['workflowAgent', 'agentRoster'])
  const [editor] = useLexicalComposerContext()

  const handleInsert = useCallback(() => {
    onInsert?.()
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
          className={cn(
            'flex items-center gap-1 system-xs-medium',
            external
              ? 'invisible rounded-sm group-focus-within/task:visible focus-visible:outline-2 focus-visible:outline-state-accent-solid'
              : 'hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          )}
          onMouseDown={(event) => event.preventDefault()}
          onClick={handleInsert}
        >
          <span aria-hidden className="i-ri-slash-commands-2 size-3.5" />
          {t(($) => $[`${i18nPrefix}.task.insert`], { ns: 'workflowAgent' })}
        </button>
      </div>
      <div
        className={cn(
          'border px-1 text-text-tertiary',
          external
            ? 'rounded-[5px] border-divider-deep system-2xs-medium'
            : 'rounded-sm border-divider-regular bg-background-default system-2xs-regular',
        )}
      >
        {external
          ? t(($) => $['external.workflow.task.characterCount'], {
              ns: 'agentRoster',
              count: taskLength,
            })
          : taskLength}
      </div>
    </div>
  )
}

export function AgentTaskField({
  id,
  value,
  readOnly,
  variant = 'native',
  variableRules,
  onChange,
  outputs,
  onOutputsChange,
  outputEditor,
}: {
  id: string
  value: string
  readOnly?: boolean
  variant?: 'native' | 'external'
  variableRules?: AgentTaskVariableRules
  onChange: (value: string) => void
  outputs: DeclaredOutputConfig[]
  onOutputsChange: (outputs: DeclaredOutputConfig[], prompt?: string) => void
  outputEditor: TaskOutputEditorOptions
}) {
  const taskLabelId = useId()
  const warningId = useId()
  const external = variant === 'external'

  const { t } = useTranslation(['workflow', 'workflowAgent'])
  const docLink = useDocLink()
  const getVarType = useWorkflowVariableType()
  const { availableVars, availableNodesWithParent } = useAvailableVarList(id)
  const [isFocus, { setTrue: setFocus, setFalse: setBlur }] = useBoolean(false)
  const [outputEditorHandle] = useState(() => createPopoverHandle<AgentOutputEditTarget>())
  const reservedNames = outputEditor.reservedNames
  const outputEditTrigger = useMemo(
    () => ({ handle: outputEditorHandle, readOnly, reservedNames }),
    [outputEditorHandle, readOnly, reservedNames],
  )

  useEffect(() => {
    if (readOnly) outputEditorHandle.close()
  }, [outputEditorHandle, readOnly])

  // The graph traversal allocates a fresh tree. Keep variable token context stable while typing.
  const [variableSnapshot, setVariableSnapshot] = useState(() =>
    variableRules ? availableVars : undefined,
  )
  const ruleVariables =
    variableRules && variableSnapshot && isEqual(variableSnapshot, availableVars)
      ? variableSnapshot
      : availableVars
  if (variableRules && ruleVariables !== variableSnapshot) setVariableSnapshot(ruleVariables)

  const selectableVariables = useMemo(
    () => variableRules?.selectableVariables(ruleVariables),
    [ruleVariables, variableRules],
  )
  const filterVar = useCallback(
    (_variable: Var, selector: ValueSelector) =>
      !variableRules || variableRules.canSelect(selector, ruleVariables),
    [ruleVariables, variableRules],
  )
  const getWarning = useCallback(
    (selector: ValueSelector) => variableRules?.getWarning(selector, ruleVariables),
    [ruleVariables, variableRules],
  )
  const warnings = variableRules
    ? matchNotSystemVars([value]).flatMap((selector) => {
        const message = getWarning(selector)
        return message ? [{ selector, message }] : []
      })
    : []

  const workflowNodesMap = availableNodesWithParent.reduce<WorkflowNodesMap>((acc, node) => {
    acc[node.id] = {
      title: node.data.title,
      type: node.data.type,
      width: node.width ?? undefined,
      height: node.height ?? undefined,
      position: node.position,
    }
    if (!external && node.data.type === BlockEnum.Start) {
      acc.sys = {
        title: t(($) => $['blocks.start'], { ns: 'workflow' }),
        type: BlockEnum.Start,
      }
    }
    return acc
  }, {})

  const taskField = (
    <Field name="agent_task" className="gap-1 px-4 py-2">
      <div className="flex h-6 items-center gap-1">
        <FieldLabel
          id={taskLabelId}
          className={cn(
            'system-sm-semibold-uppercase! text-text-secondary',
            !external && 'min-w-0 py-1',
          )}
        >
          {t(($) => $[`${i18nPrefix}.task.label`], { ns: 'workflowAgent' })}
        </FieldLabel>
        <Infotip>
          <InfotipTrigger aria-labelledby={taskLabelId} />
          <InfotipContent aria-labelledby={taskLabelId}>
            {t(($) => $[`${i18nPrefix}.task.tooltip`], { ns: 'workflowAgent' })}
            {!external && (
              <>
                {' '}
                <TextLink href={docLink('/use-dify/nodes/agent#give-it-a-task')} target="_blank">
                  {t(($) => $[`${i18nPrefix}.task.learnMore`], { ns: 'workflowAgent' })}
                </TextLink>
              </>
            )}
          </InfotipContent>
        </Infotip>
      </div>
      <div
        className={cn(
          'p-0.5',
          external
            ? 'group/task h-30 rounded-[10px] bg-transparent focus-within:bg-linear-to-r focus-within:from-components-input-border-active-prompt-1 focus-within:to-components-input-border-active-prompt-2'
            : [
                'h-80 rounded-[9px]!',
                isFocus
                  ? 'bg-linear-to-r from-components-input-border-active-prompt-1 to-components-input-border-active-prompt-2'
                  : 'bg-transparent',
                readOnly && 'pointer-events-none',
              ],
        )}
      >
        <div
          className={cn(
            'flex h-full flex-col rounded-lg',
            external
              ? 'bg-components-input-bg-normal group-focus-within/task:bg-background-default'
              : isFocus
                ? 'bg-background-default'
                : 'bg-components-input-bg-normal',
          )}
        >
          <AgentOutputEditPopoverContext value={outputEditTrigger}>
            <PromptEditor
              aria-labelledby={taskLabelId}
              aria-describedby={warnings.length ? warningId : undefined}
              aria-invalid={warnings.length > 0 || undefined}
              wrapperClassName="flex h-full flex-col"
              value={value}
              onChange={onChange}
              editable={!readOnly}
              compact
              className="min-h-0 flex-1 overflow-y-auto px-3 py-2"
              placeholderClassName="px-3 py-2"
              placeholder={t(($) => $[`${i18nPrefix}.task.placeholder`], { ns: 'workflowAgent' })}
              onFocus={external ? undefined : setFocus}
              onBlur={external ? undefined : setBlur}
              workflowVariableBlock={{
                show: true,
                variables: availableVars,
                selectableVariables,
                filterVar: variableRules ? filterVar : undefined,
                getWarning: variableRules ? getWarning : undefined,
                getVarType,
                workflowNodesMap,
              }}
              isSupportFileVar
              agentOutputBlock={{
                show: true,
                outputs,
                onChange: onOutputsChange,
              }}
            >
              {(external || isFocus) && (
                <AgentTaskToolbar
                  taskLength={value.length}
                  external={external}
                  onInsert={external ? undefined : setFocus}
                />
              )}
            </PromptEditor>
          </AgentOutputEditPopoverContext>
        </div>
      </div>
      {external && (
        <div
          id={warningId}
          role="status"
          className="space-y-1 system-xs-regular wrap-break-word text-text-warning empty:absolute"
        >
          {warnings.map(({ selector, message }) => (
            <p key={selector.join('.')}>{message}</p>
          ))}
        </div>
      )}
    </Field>
  )

  return (
    <>
      {taskField}
      <Popover
        handle={outputEditorHandle}
        onOpenChange={(open, details) => {
          if (!open) return
          if (readOnly) details.cancel()
          else outputEditor.onOpen?.()
        }}
      >
        {({ payload }) =>
          payload && (
            <TaskOutputEditorContent
              target={payload}
              outputs={outputs}
              isOutputDefaultValid={outputEditor.isOutputDefaultValid}
              reservedNames={reservedNames}
              onCancel={() => outputEditorHandle.close()}
              onSave={(edit) => {
                if (!readOnly) outputEditor.onSave(edit)
                outputEditorHandle.close()
              }}
            />
          )
        }
      </Popover>
    </>
  )
}
