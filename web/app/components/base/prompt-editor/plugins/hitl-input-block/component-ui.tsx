'use client'
import type { WorkflowNodesMap } from '../../types'
import type { FormInputItem } from '@/app/components/workflow/nodes/human-input/types'
import type { Type } from '@/app/components/workflow/nodes/llm/types'
import type { ValueSelector, Var } from '@/app/components/workflow/types'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  createDefaultParagraphFormInput,
  isDateFormInput,
  isDateTimeFormInput,
  isFileFormInput,
  isParagraphFormInput,
  isSelectFormInput,
} from '@/app/components/workflow/nodes/human-input/types'
import InputField from './input-field'
import VariableBlock from './variable-block'

const i18nPrefix = 'nodes.humanInput.insertInputField'

type HITLInputComponentUIProps = {
  nodeId: string
  varName: string
  formInput?: FormInputItem
  unavailableVariableNames?: string[]
  onChange: (input: FormInputItem) => void
  onRename: (payload: FormInputItem, oldName: string) => void
  onRemove: (varName: string) => void
  workflowNodesMap: WorkflowNodesMap
  environmentVariables?: Var[]
  conversationVariables?: Var[]
  ragVariables?: Var[]
  getVarType?: (payload: { nodeId: string; valueSelector: ValueSelector }) => Type
  readonly?: boolean
}

const EMPTY_STRING_ARRAY: string[] = []
const EMPTY_WORKFLOW_NODES_MAP: WorkflowNodesMap = {}

const HITLInputComponentUI = ({
  nodeId,
  varName,
  formInput,
  unavailableVariableNames = EMPTY_STRING_ARRAY,
  onChange,
  onRename,
  onRemove,
  workflowNodesMap = EMPTY_WORKFLOW_NODES_MAP,
  getVarType,
  environmentVariables,
  conversationVariables,
  ragVariables,
  readonly,
}: HITLInputComponentUIProps) => {
  const { t } = useTranslation(['appDebug', 'common', 'workflow', 'workflowHumanInput'])
  const resolvedFormInput = formInput || createDefaultParagraphFormInput(varName)
  const paragraphDefault = isParagraphFormInput(resolvedFormInput)
    ? resolvedFormInput.default
    : null
  const [isShowEditModal, setIsShowEditModal] = useState(false)
  const hideEditModal = useCallback(() => setIsShowEditModal(false), [])
  const [prevReadonly, setPrevReadonly] = useState(readonly)
  if (prevReadonly !== readonly) {
    setPrevReadonly(readonly)
    if (readonly) setIsShowEditModal(false)
  }

  // Lexical delegate the click make it unable to add click by the method of react
  const editBtnRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const editBtn = editBtnRef.current
    const handleEditClick = () => setIsShowEditModal(true)
    if (editBtn) editBtn.addEventListener('click', handleEditClick)

    return () => {
      if (editBtn) editBtn.removeEventListener('click', handleEditClick)
    }
  }, [readonly])

  const removeBtnRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const removeBtn = removeBtnRef.current
    const removeHandler = () => onRemove(varName)
    if (removeBtn) removeBtn.addEventListener('click', removeHandler)

    return () => {
      if (removeBtn) removeBtn.removeEventListener('click', removeHandler)
    }
  }, [onRemove, varName, readonly])

  const handleChange = useCallback(
    (newPayload: FormInputItem) => {
      if (
        newPayload.output_variable_name !== varName &&
        unavailableVariableNames.includes(newPayload.output_variable_name)
      )
        return

      if (varName === newPayload.output_variable_name) onChange(newPayload)
      else onRename(newPayload, varName)
      hideEditModal()
    },
    [hideEditModal, onChange, onRename, unavailableVariableNames, varName],
  )

  const isDefaultValueVariable = useMemo(() => {
    return paragraphDefault?.type === 'variable'
  }, [paragraphDefault])
  const inputTypeLabel = useMemo(() => {
    if (isParagraphFormInput(resolvedFormInput))
      return t(($) => $['variableConfig.paragraph'], { ns: 'appDebug' })
    if (isSelectFormInput(resolvedFormInput))
      return t(($) => $['variableConfig.select'], { ns: 'appDebug' })
    if (isDateFormInput(resolvedFormInput))
      return t(($) => $['variableConfig.date'], { ns: 'appDebug' })
    if (isDateTimeFormInput(resolvedFormInput))
      return t(($) => $['variableConfig.datetime'], { ns: 'appDebug' })
    if (isFileFormInput(resolvedFormInput))
      return t(($) => $['variableConfig.single-file'], { ns: 'appDebug' })
    return t(($) => $['variableConfig.multi-files'], { ns: 'appDebug' })
  }, [resolvedFormInput, t])
  const variableSelector = useMemo(() => {
    if (isDefaultValueVariable) return paragraphDefault?.selector || []
    if (isSelectFormInput(resolvedFormInput) && resolvedFormInput.option_source.type === 'variable')
      return resolvedFormInput.option_source.selector
    return null
  }, [isDefaultValueVariable, paragraphDefault?.selector, resolvedFormInput])
  const summaryText = useMemo(() => {
    if (isParagraphFormInput(resolvedFormInput)) return paragraphDefault?.value || inputTypeLabel

    if (isSelectFormInput(resolvedFormInput)) {
      if (resolvedFormInput.option_source.type === 'variable')
        return t(($) => $[`${i18nPrefix}.variable`], { ns: 'workflowHumanInput' })
      return resolvedFormInput.option_source.value.join(', ') || inputTypeLabel
    }

    return inputTypeLabel
  }, [inputTypeLabel, paragraphDefault?.value, resolvedFormInput, t])

  return (
    <div className="group relative flex h-8 w-full items-center rounded-lg border-[1.5px] border-components-input-border-active bg-background-default-hover ps-1.5 pe-0.5 select-none">
      <div className="absolute inset-s-2.5 -top-3">
        <div className="absolute bottom-1 h-[1.5px] w-full bg-background-default-subtle"></div>
        <div className="relative flex items-center space-x-0.5 px-1 text-text-accent-light-mode-only">
          <span aria-hidden className="i-custom-vender-workflow-variable-x size-3" />
          <div className="system-xs-medium">{varName}</div>
        </div>
      </div>

      <div className="flex w-full items-center gap-x-2 pe-5">
        <div className="min-w-0 grow">
          {variableSelector ? (
            <VariableBlock
              variables={variableSelector}
              workflowNodesMap={workflowNodesMap}
              getVarType={getVarType}
              environmentVariables={environmentVariables}
              conversationVariables={conversationVariables}
              ragVariables={ragVariables}
            />
          ) : (
            <div className="max-w-full truncate system-xs-medium text-components-input-text-filled">
              {summaryText}
            </div>
          )}
        </div>
        <div className="shrink-0 system-2xs-medium text-text-tertiary uppercase">
          {inputTypeLabel}
        </div>

        {/* Actions */}
        {!readonly && (
          <div className="hidden h-full shrink-0 items-center space-x-1 group-hover:flex">
            <div className="flex h-full items-center" ref={editBtnRef}>
              <IconButton size="sm" aria-label={t(($) => $['operation.edit'], { ns: 'common' })}>
                <span className="i-ri-edit-line size-4 text-text-tertiary" aria-hidden="true" />
              </IconButton>
            </div>

            <div className="flex h-full items-center" ref={removeBtnRef}>
              <IconButton size="sm" aria-label={t(($) => $['operation.remove'], { ns: 'common' })}>
                <span
                  className="i-ri-delete-bin-line size-4 text-text-tertiary"
                  aria-hidden="true"
                />
              </IconButton>
            </div>
          </div>
        )}
      </div>

      <Dialog
        open={isShowEditModal}
        disablePointerDismissal
        onOpenChange={(open) => {
          if (!open) hideEditModal()
        }}
      >
        <DialogContent className="w-93">
          <InputField
            nodeId={nodeId}
            isEdit
            payload={formInput}
            unavailableVariableNames={unavailableVariableNames}
            onChange={handleChange}
            onCancel={hideEditModal}
          />
        </DialogContent>
      </Dialog>
    </div>
  )
}

export default memo(HITLInputComponentUI)
