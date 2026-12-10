import type { DeclaredOutputConfig } from '@dify/contracts/api/console/apps/types.gen'
import type { ReactNode } from 'react'
import type {
  AgentOutputVariablesProps,
  DeclaredOutputChildConfig,
  EditableOutputConfig,
  EditingState,
} from './utils'
import { Button } from '@langgenius/dify-ui/button'
import { Fieldset } from '@langgenius/dify-ui/fieldset'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Separator } from '@langgenius/dify-ui/separator'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { useDocLink } from '@/context/i18n'
import OutputVars from '../../../_base/components/output-vars'
import { AGENT_V2_RESERVED_OUTPUT_NAMES } from '../../output-variables'
import { OutputEditCard } from './edit-card'
import {
  canOutputHaveChildren,
  createDraft,
  deleteOutputChildAtPath,
  getOutputChildren,
  getOutputChildrenAtPath,
  getOutputDescription,
  getOutputDisplayType,
  getOutputTypeOptionValue,
  insertOutputChildAtPath,
  toDeclaredOutputChild,
  updateOutputChildAtPath,
} from './utils'

function OutputRow({
  output,
  editable,
  onAddChild,
  onDelete,
  onEdit,
}: {
  output: EditableOutputConfig
  editable: boolean
  onAddChild?: () => void
  onDelete: () => void
  onEdit: () => void
}) {
  const { t } = useTranslation(['workflow', 'common', 'workflowAgent'])
  const description = editable ? output.description || '' : getOutputDescription(output, t)
  return (
    <div className="group flex min-h-12 flex-col rounded-lg py-0.5 focus-within:bg-state-base-hover hover:bg-state-base-hover">
      <div className="flex h-6 items-center gap-x-1 ps-1 pe-0.5">
        <div className="flex min-w-0 grow items-center gap-x-1">
          <span className="flex h-5 min-w-0 items-center px-1">
            <span className="truncate code-sm-semibold leading-4 text-text-primary">
              {output.name}
            </span>
          </span>
          <span className="flex h-5 shrink-0 items-center px-1 system-xs-medium text-text-tertiary">
            {getOutputDisplayType(output)}
          </span>
          {output.required && (
            <span className="flex h-3 shrink-0 items-center px-1 system-2xs-medium-uppercase text-text-warning">
              {t(($) => $['nodes.agent.outputVars.requiredLabel'], { ns: 'workflowAgent' })}
            </span>
          )}
        </div>
        {editable && (
          <div className="pointer-events-none flex shrink-0 items-center gap-x-0.5 opacity-0 group-focus-within:pointer-events-auto group-focus-within:opacity-100 group-hover:pointer-events-auto group-hover:opacity-100">
            {onAddChild && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <IconButton
                      aria-label={`${t(($) => $['operation.add'], { ns: 'common' })} ${output.name}`}
                      className="hover:bg-state-base-hover-alt"
                      onClick={onAddChild}
                    >
                      <span aria-hidden="true" className="i-ri-add-circle-line size-4" />
                    </IconButton>
                  }
                />
                <TooltipContent>{t(($) => $['operation.add'], { ns: 'common' })}</TooltipContent>
              </Tooltip>
            )}
            <Tooltip>
              <TooltipTrigger
                render={
                  <IconButton
                    aria-label={t(($) => $['nodes.agent.outputVars.edit'], {
                      ns: 'workflowAgent',
                      name: output.name,
                    })}
                    className="hover:bg-state-base-hover-alt"
                    onClick={onEdit}
                  >
                    <span aria-hidden="true" className="i-ri-pencil-line size-4" />
                  </IconButton>
                }
              />
              <TooltipContent>{t(($) => $['operation.edit'], { ns: 'common' })}</TooltipContent>
            </Tooltip>
            <Tooltip>
              <TooltipTrigger
                render={
                  <IconButton
                    aria-label={t(($) => $['nodes.agent.outputVars.delete'], {
                      ns: 'workflowAgent',
                      name: output.name,
                    })}
                    tone="destructive"
                    className="hover:bg-state-base-hover-alt"
                    onClick={onDelete}
                  >
                    <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
                  </IconButton>
                }
              />
              <TooltipContent>{t(($) => $['operation.delete'], { ns: 'common' })}</TooltipContent>
            </Tooltip>
          </div>
        )}
      </div>
      {description && (
        <div className="truncate px-2 pb-1 system-xs-regular text-text-tertiary">{description}</div>
      )}
    </div>
  )
}

function ChildOutputFrame({ children, depth }: { children: ReactNode; depth: number }) {
  return (
    <div className="flex items-stretch">
      {Array.from({ length: depth }, (_, index) => (
        <div key={index} aria-hidden="true" className="flex w-5 shrink-0 justify-center">
          <div className="w-px bg-divider-subtle" />
        </div>
      ))}
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  )
}

function ExternalAgentOutputHelp({ titleId }: { titleId: string }) {
  const { t } = useTranslation(['workflowAgent', 'common'])
  const docLink = useDocLink({ product: 'self-host' })

  return (
    <Infotip>
      <InfotipTrigger aria-label={t(($) => $['nodes.agent.outputVars.help'])} />
      <InfotipContent aria-labelledby={titleId}>
        {t(($) => $['nodes.agent.outputVars.tip'])}{' '}
        <TextLink href={docLink('/use-dify/nodes/agent#external-outputs')} target="_blank">
          {t(($) => $['operation.learnMore'], { ns: 'common' })}
        </TextLink>
      </InfotipContent>
    </Infotip>
  )
}

const EMPTY_CHILD_PATH: number[] = []

type ChildOutputGroupProps = {
  output: DeclaredOutputConfig
  outputIndex: number
  depth: number
  childOutputs: DeclaredOutputChildConfig[]
  editable: boolean
  parentPath: number[]
  editingState: EditingState | null
  onEditOutput: (index: number) => void
  onNewChild: (outputIndex: number, parentPath: number[]) => void
  onEditChild: (outputIndex: number, childPath: number[], child: DeclaredOutputChildConfig) => void
  onDeleteChild: (outputIndex: number, childPath: number[]) => void
  onConfirm: (output: DeclaredOutputConfig, state: EditingState) => void | false
  onCancel: () => void
}

function ChildOutputGroup({
  output,
  outputIndex,
  depth,
  childOutputs,
  editable,
  parentPath,
  editingState,
  onEditOutput,
  onNewChild,
  onEditChild,
  onDeleteChild,
  onConfirm,
  onCancel,
}: ChildOutputGroupProps) {
  return (
    <>
      {childOutputs.map((child, childIndex) => {
        const childPath = [...parentPath, childIndex]
        const nestedChildren = getOutputChildren(child)
        const isEditingChild =
          editingState?.outputIndex === outputIndex && pathsEqual(editingState.childPath, childPath)
        return (
          <div
            key={`${childPath.join('.')}-${child.name}-${getOutputTypeOptionValue(child)}`}
            className="flex flex-col"
          >
            {isEditingChild ? (
              <ChildOutputFrame depth={depth}>
                <OutputEditCard
                  allowDefaultValue={false}
                  editingIndex={childIndex}
                  existingOutputs={getOutputChildrenAtPath(output, parentPath)}
                  parentOutput={{
                    name: output.name,
                    onEdit: () => onEditOutput(outputIndex),
                  }}
                  state={editingState}
                  onCancel={onCancel}
                  onConfirm={onConfirm}
                />
              </ChildOutputFrame>
            ) : (
              <ChildOutputFrame depth={depth}>
                <OutputRow
                  output={child}
                  editable={editable}
                  onAddChild={
                    editable && canOutputHaveChildren(child)
                      ? () => onNewChild(outputIndex, childPath)
                      : undefined
                  }
                  onDelete={() => onDeleteChild(outputIndex, childPath)}
                  onEdit={() => onEditChild(outputIndex, childPath, child)}
                />
              </ChildOutputFrame>
            )}
            <ChildOutputGroup
              output={output}
              outputIndex={outputIndex}
              depth={depth + 1}
              childOutputs={nestedChildren}
              editable={editable}
              parentPath={childPath}
              editingState={editingState}
              onEditOutput={onEditOutput}
              onNewChild={onNewChild}
              onEditChild={onEditChild}
              onDeleteChild={onDeleteChild}
              onConfirm={onConfirm}
              onCancel={onCancel}
            />
            {editingState?.outputIndex === outputIndex &&
              pathsEqual(editingState.parentPath, childPath) && (
                <ChildOutputFrame depth={depth + 1}>
                  <OutputEditCard
                    allowDefaultValue={false}
                    existingOutputs={nestedChildren}
                    parentOutput={{
                      name: output.name,
                      onEdit: () => onEditOutput(outputIndex),
                    }}
                    state={editingState}
                    onCancel={onCancel}
                    onConfirm={onConfirm}
                  />
                </ChildOutputFrame>
              )}
          </div>
        )
      })}
    </>
  )
}

export function AgentOutputVariables({
  outputs,
  onChange,
  isOutputDefaultValid,
  collapsed,
  onCollapse,
  disabled,
  showHelp,
  reservedOutputNames = AGENT_V2_RESERVED_OUTPUT_NAMES,
}: AgentOutputVariablesProps) {
  const { t } = useTranslation(['workflowAgent'])
  const titleId = useId()
  const [editingState, setEditingState] = useState<EditingState | null>(null)
  const [internalCollapsed, setInternalCollapsed] = useState(true)
  const isCollapsed = collapsed ?? internalCollapsed
  const handleCollapseChange = onCollapse ?? setInternalCollapsed
  function handleNewOutput() {
    setEditingState({ draft: createDraft() })
  }
  function handleEditOutput(index: number) {
    setEditingState({ outputIndex: index, draft: createDraft(outputs[index]) })
  }
  function handleNewChild(outputIndex: number, parentPath: number[]) {
    setEditingState({ outputIndex, parentPath, draft: createDraft() })
  }
  function handleEditChild(
    outputIndex: number,
    childPath: number[],
    child: DeclaredOutputChildConfig,
  ) {
    setEditingState({ outputIndex, childPath, draft: createDraft(child) })
  }
  function handleDeleteOutput(index: number) {
    onChange(outputs.filter((_, outputIndex) => outputIndex !== index))
  }
  function cancelEditing() {
    setEditingState(null)
  }
  function handleDeleteChild(outputIndex: number, childPath: number[]) {
    const parent = outputs[outputIndex]
    if (!parent) return

    onChange(
      outputs.map((item, itemIndex) =>
        itemIndex === outputIndex ? deleteOutputChildAtPath(item, childPath) : item,
      ),
    )
  }
  function handleConfirm(output: DeclaredOutputConfig, state: EditingState) {
    const { outputIndex, parentPath, childPath } = state
    if (outputIndex == null) {
      onChange([...outputs, output])
    } else {
      const parent = outputs[outputIndex]
      if (!parent) return

      let nextOutput = output
      if (parentPath)
        nextOutput = insertOutputChildAtPath(parent, parentPath, toDeclaredOutputChild(output))
      else if (childPath)
        nextOutput = updateOutputChildAtPath(parent, childPath, toDeclaredOutputChild(output))

      if ((parentPath || childPath) && isOutputDefaultValid?.(nextOutput) === false) return false

      onChange(outputs.map((item, index) => (index === outputIndex ? nextOutput : item)))
    }
    setEditingState(null)
  }

  return (
    <OutputVars
      collapsed={isCollapsed}
      onCollapse={handleCollapseChange}
      titleId={showHelp ? titleId : undefined}
      help={showHelp && <ExternalAgentOutputHelp titleId={titleId} />}
    >
      <Fieldset disabled={disabled} className="pb-2">
        <div className="flex flex-col">
          {outputs.map((output, index) => {
            const editable = !reservedOutputNames.has(output.name)
            const children = getOutputChildren(output)
            const isEditingOutput =
              editingState?.outputIndex === index &&
              !editingState.childPath &&
              !editingState.parentPath
            return (
              <div
                key={`${output.name}-${getOutputTypeOptionValue(output)}`}
                className="flex flex-col"
              >
                {isEditingOutput ? (
                  <OutputEditCard
                    key={`${output.name}-editing`}
                    editingIndex={index}
                    existingOutputs={outputs}
                    isOutputDefaultValid={isOutputDefaultValid}
                    reservedNames={reservedOutputNames}
                    state={editingState}
                    onCancel={() => setEditingState(null)}
                    onConfirm={handleConfirm}
                  />
                ) : (
                  <OutputRow
                    output={output}
                    editable={editable}
                    onAddChild={
                      editable && canOutputHaveChildren(output)
                        ? () => handleNewChild(index, [])
                        : undefined
                    }
                    onDelete={() => handleDeleteOutput(index)}
                    onEdit={() => handleEditOutput(index)}
                  />
                )}
                <ChildOutputGroup
                  output={output}
                  outputIndex={index}
                  depth={1}
                  childOutputs={children}
                  editable={editable}
                  parentPath={EMPTY_CHILD_PATH}
                  editingState={editingState}
                  onEditOutput={handleEditOutput}
                  onNewChild={handleNewChild}
                  onEditChild={handleEditChild}
                  onDeleteChild={handleDeleteChild}
                  onConfirm={handleConfirm}
                  onCancel={cancelEditing}
                />
                {editingState?.outputIndex === index &&
                  editingState.parentPath &&
                  !editingState.parentPath.length && (
                    <ChildOutputFrame depth={1}>
                      <OutputEditCard
                        allowDefaultValue={false}
                        existingOutputs={children}
                        parentOutput={{ name: output.name, onEdit: () => handleEditOutput(index) }}
                        state={editingState}
                        onCancel={() => setEditingState(null)}
                        onConfirm={handleConfirm}
                      />
                    </ChildOutputFrame>
                  )}
              </div>
            )
          })}
          <div className="py-1">
            <Separator decorative orientation="horizontal" className="my-2 bg-divider-subtle" />
          </div>
          {editingState && editingState.outputIndex == null ? (
            <OutputEditCard
              existingOutputs={outputs}
              isOutputDefaultValid={isOutputDefaultValid}
              reservedNames={reservedOutputNames}
              state={editingState}
              onCancel={() => setEditingState(null)}
              onConfirm={handleConfirm}
            />
          ) : (
            <div className="pt-1">
              <Button
                size="small"
                variant="tertiary"
                className="h-6 w-full rounded-md bg-components-input-bg-normal text-text-secondary hover:bg-state-base-hover"
                onClick={handleNewOutput}
              >
                <span aria-hidden="true" className="i-ri-add-line size-3.5" />
                {t(($) => $['nodes.agent.outputVars.newOutput'], { ns: 'workflowAgent' })}
              </Button>
            </div>
          )}
        </div>
      </Fieldset>
    </OutputVars>
  )
}

function pathsEqual(left?: number[], right?: number[]) {
  if (!left || !right || left.length !== right.length) return false

  return left.every((item, index) => item === right[index])
}
