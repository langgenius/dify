import type { FormInputItem, HumanInputSharedNodeType, UserAction } from './types'
import type { Node, NodeOutPutVar } from '@/app/components/workflow/types'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import copy from 'copy-to-clipboard'
import { useId, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import OutputVars, { VarItem } from '@/app/components/workflow/nodes/_base/components/output-vars'
import Split from '@/app/components/workflow/nodes/_base/components/split'
import { useNodePanelWidth } from '@/app/components/workflow/nodes/_base/hooks/use-node-panel-width'
import { VarType } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { isHumanInputV2NodeData } from '../../human-input-v2/types'
import FormContent from '../components/form-content'
import { FormContentPreviewTrigger } from '../components/form-content-preview'
import TimeoutInput from '../components/timeout'
import UserActionItem from '../components/user-action'
import { UserActionButtonType } from './types'

const i18nPrefix = 'nodes.humanInput'

const getOutputVarType = (input: FormInputItem): VarType => {
  if (input.type === 'file') return VarType.file
  if (input.type === 'file-list') return VarType.arrayFile
  return VarType.string
}

type ActionRowKeyEntry = {
  action: UserAction
  key: string
}

type ActionRowKeysState = {
  nodeId: string
  actions: UserAction[]
  entries: ActionRowKeyEntry[]
  nextKeyId: number
}

const createInitialActionRowKeysState = (
  nodeId: string,
  actions: UserAction[],
): ActionRowKeysState => {
  let nextKeyId = 0
  const entries = actions.map((action) => {
    nextKeyId += 1
    return { action, key: `${nodeId}-action-${nextKeyId}` }
  })
  return { nodeId, actions, entries, nextKeyId }
}

const reconcileActionRowKeysState = (
  prev: ActionRowKeysState,
  nodeId: string,
  actions: UserAction[],
): ActionRowKeysState => {
  if (prev.nodeId !== nodeId) return createInitialActionRowKeysState(nodeId, actions)

  const prevEntries = prev.entries
  const usedPrevIndices = new Set<number>()
  const matchedKeys: Array<string | undefined> = Array.from({ length: actions.length })

  // Pass 1: preserve exact object references first.
  actions.forEach((action, index) => {
    const prevIndex = prevEntries.findIndex(
      (entry, entryIndex) => !usedPrevIndices.has(entryIndex) && entry.action === action,
    )
    if (prevIndex !== -1) {
      usedPrevIndices.add(prevIndex)
      matchedKeys[index] = prevEntries[prevIndex]!.key
    }
  })

  // Pass 2: match freshly cloned objects (such as collaboration updates) by non-empty action ID,
  // preferring the same position when duplicate IDs temporarily exist.
  actions.forEach((action, index) => {
    if (matchedKeys[index] !== undefined || !action.id) return
    if (
      index < prevEntries.length &&
      !usedPrevIndices.has(index) &&
      prevEntries[index]!.action.id === action.id
    ) {
      usedPrevIndices.add(index)
      matchedKeys[index] = prevEntries[index]!.key
      return
    }
    const prevIndex = prevEntries.findIndex(
      (entry, entryIndex) => !usedPrevIndices.has(entryIndex) && entry.action.id === action.id,
    )
    if (prevIndex !== -1) {
      usedPrevIndices.add(prevIndex)
      matchedKeys[index] = prevEntries[prevIndex]!.key
    }
  })

  // Pass 3: match in-place edits (renaming or clearing an ID) when row count is unchanged,
  // or match cloned empty-ID rows at the same index when another row was added/removed.
  actions.forEach((action, index) => {
    if (
      matchedKeys[index] !== undefined ||
      index >= prevEntries.length ||
      usedPrevIndices.has(index)
    )
      return
    const prevAction = prevEntries[index]!.action
    if (actions.length === prevEntries.length || (!action.id && !prevAction.id)) {
      usedPrevIndices.add(index)
      matchedKeys[index] = prevEntries[index]!.key
    }
  })

  // Pass 4: assign fresh keys to newly added rows.
  let nextKeyId = prev.nextKeyId
  const entries = actions.map((action, index) => {
    const existingKey = matchedKeys[index]
    if (existingKey !== undefined) return { action, key: existingKey }
    nextKeyId += 1
    return { action, key: `${nodeId}-action-${nextKeyId}` }
  })

  return { nodeId, actions, entries, nextKeyId }
}

export type HumanInputSharedPanelConfig<T extends HumanInputSharedNodeType> = {
  readOnly: boolean
  inputs: T
  editorKey: number
  structuredOutputCollapsed: boolean
  setStructuredOutputCollapsed: (collapsed: boolean) => void
  handleUserActionAdd: (action: UserAction) => void
  handleUserActionChange: (index: number, action: UserAction) => void
  handleUserActionDelete: (actionId: string) => void
  handleTimeoutChange: (value: { timeout: number; unit: 'hour' | 'day' }) => void
  handleFormContentChange: (value: string) => void
  handleFormInputsChange: (inputs: FormInputItem[]) => void
  handleFormInputItemRename: (input: FormInputItem, oldName: string) => void
  handleFormInputItemRemove: (name: string) => void
}

type HumanInputSharedPanelSectionsProps<T extends HumanInputSharedNodeType> = {
  id: string
  config: HumanInputSharedPanelConfig<T>
  availableVars: NodeOutPutVar[]
  availableNodes: Node[]
}

const HumanInputSharedPanelSections = <T extends HumanInputSharedNodeType>({
  id,
  config,
  availableVars,
  availableNodes,
}: HumanInputSharedPanelSectionsProps<T>) => {
  const { t } = useTranslation(['workflow', 'workflowHumanInput', 'common', 'share'])
  const actionsLabelId = useId()
  const formContentLabelId = useId()
  const {
    readOnly,
    inputs,
    handleUserActionAdd,
    handleUserActionChange,
    handleUserActionDelete,
    handleTimeoutChange,
    handleFormContentChange,
    handleFormInputsChange,
    handleFormInputItemRename,
    handleFormInputItemRemove,
    editorKey,
    structuredOutputCollapsed,
    setStructuredOutputCollapsed,
  } = config
  const [isExpandFormContent, setIsExpandFormContent] = useState(false)
  const { width: nodePanelWidth } = useNodePanelWidth()

  const addActionRef = useRef<HTMLButtonElement>(null)
  const actionsRef = useRef<HTMLDivElement>(null)
  const actionFocusRef = useRef<number | undefined>(undefined)
  const [actionRowKeysState, setActionRowKeysState] = useState(() =>
    createInitialActionRowKeysState(id, inputs.user_actions),
  )
  const currentActionRowKeysState =
    actionRowKeysState.nodeId === id && actionRowKeysState.actions === inputs.user_actions
      ? actionRowKeysState
      : reconcileActionRowKeysState(actionRowKeysState, id, inputs.user_actions)
  if (currentActionRowKeysState !== actionRowKeysState)
    setActionRowKeysState(currentActionRowKeysState)

  useLayoutEffect(() => {
    const index = actionFocusRef.current
    if (index === undefined) return
    actionFocusRef.current = undefined
    const input = inputs.user_actions[index]
      ? actionsRef.current?.children[index]?.querySelector<HTMLInputElement>('input')
      : undefined
    if (input) input.focus()
    else addActionRef.current?.focus()
  }, [inputs.user_actions])
  const onAddUserAction = () => {
    const existingIds = new Set(inputs.user_actions.map((action) => action.id))
    let index = inputs.user_actions.length + 1
    while (existingIds.has(`action_${index}`)) index += 1
    handleUserActionAdd({
      id: `action_${index}`,
      title: t(($) => $[`${i18nPrefix}.userActions.defaultTitle`], {
        ns: 'workflowHumanInput',
        index,
      }),
      button_style: UserActionButtonType.Default,
    })
  }

  return (
    <>
      <div
        data-expanded={isExpandFormContent || undefined}
        className="px-4 py-2 data-expanded:fixed data-expanded:inset-e-1 data-expanded:top-61 data-expanded:bottom-2 data-expanded:z-10 data-expanded:flex data-expanded:flex-col data-expanded:rounded-b-2xl data-expanded:bg-components-panel-bg"
        style={{ width: isExpandFormContent ? nodePanelWidth : '100%' }}
      >
        <div className="mb-1 flex shrink-0 items-center justify-between">
          <div className="flex h-6 items-center gap-0.5">
            <div
              id={formContentLabelId}
              className="system-sm-semibold-uppercase text-text-secondary"
            >
              {t(($) => $[`${i18nPrefix}.formContent.title`], { ns: 'workflowHumanInput' })}
            </div>
            <Infotip>
              <InfotipTrigger aria-labelledby={formContentLabelId} />
              <InfotipContent aria-labelledby={formContentLabelId}>
                {t(($) => $[`${i18nPrefix}.formContent.tooltip`], { ns: 'workflowHumanInput' })}
              </InfotipContent>
            </Infotip>
          </div>
          {!readOnly && (
            <div className="flex items-center">
              <FormContentPreviewTrigger
                content={inputs.form_content}
                formInputs={inputs.inputs}
                userActions={inputs.user_actions}
                nodeId={isHumanInputV2NodeData(inputs) ? id : undefined}
                availableVars={availableVars}
                availableNodes={availableNodes}
              />
              <div className="mx-2 h-3 w-px bg-divider-regular" />
              <div className="flex items-center space-x-1">
                <IconButton
                  type="button"
                  aria-label={t(($) => $['operation.copy'], { ns: 'common' })}
                  onClick={() => {
                    copy(inputs.form_content)
                    toast.success(t(($) => $['actionMsg.copySuccessfully'], { ns: 'common' }))
                  }}
                >
                  <span className="i-ri-clipboard-line size-4 text-text-secondary" aria-hidden />
                </IconButton>
                <IconButton
                  type="button"
                  aria-label={t(($) => $[isExpandFormContent ? 'chat.collapse' : 'chat.expand'], {
                    ns: 'share',
                  })}
                  data-expanded={isExpandFormContent || undefined}
                  className="text-text-secondary data-expanded:bg-state-accent-active data-expanded:text-text-accent"
                  onClick={() => setIsExpandFormContent((prev) => !prev)}
                >
                  {isExpandFormContent ? (
                    <span className="i-ri-collapse-diagonal-line size-4" aria-hidden />
                  ) : (
                    <span className="i-ri-expand-diagonal-line size-4" aria-hidden />
                  )}
                </IconButton>
              </div>
            </div>
          )}
        </div>
        <FormContent
          editorKey={editorKey}
          nodeId={id}
          value={inputs.form_content}
          onChange={handleFormContentChange}
          formInputs={inputs.inputs}
          onFormInputsChange={handleFormInputsChange}
          onFormInputItemRename={handleFormInputItemRename}
          onFormInputItemRemove={handleFormInputItemRemove}
          isExpand={isExpandFormContent}
          availableVars={availableVars}
          availableNodes={availableNodes}
          readonly={readOnly}
        />
      </div>

      <div className="px-4 py-2">
        <div className="mb-1 flex items-center justify-between">
          <div className="flex items-center gap-0.5">
            <div id={actionsLabelId} className="system-sm-semibold-uppercase text-text-secondary">
              {t(($) => $[`${i18nPrefix}.userActions.title`], { ns: 'workflowHumanInput' })}
            </div>
            <Infotip>
              <InfotipTrigger aria-labelledby={actionsLabelId} />
              <InfotipContent aria-labelledby={actionsLabelId}>
                {t(($) => $[`${i18nPrefix}.userActions.tooltip`], { ns: 'workflowHumanInput' })}
              </InfotipContent>
            </Infotip>
          </div>
          {!readOnly && (
            <div className="flex items-center px-1">
              <IconButton
                ref={addActionRef}
                aria-label={t(($) => $['operation.add'], { ns: 'common' })}
                onClick={onAddUserAction}
              >
                <span className="i-ri-add-line size-4" aria-hidden />
              </IconButton>
            </div>
          )}
        </div>
        {!inputs.user_actions.length && (
          <div className="flex items-center justify-center rounded-[10px] bg-background-section p-3 system-xs-regular text-text-tertiary">
            {t(($) => $[`${i18nPrefix}.userActions.emptyTip`], { ns: 'workflowHumanInput' })}
          </div>
        )}
        {!!currentActionRowKeysState.entries.length && (
          <div ref={actionsRef} className="space-y-2">
            {currentActionRowKeysState.entries.map(({ action, key }, index) => (
              <UserActionItem
                key={key}
                data={action}
                onChange={(data) => handleUserActionChange(index, data)}
                onDelete={(actionId) => {
                  actionFocusRef.current = Math.max(
                    0,
                    Math.min(index, inputs.user_actions.length - 2),
                  )
                  handleUserActionDelete(actionId)
                }}
                readonly={readOnly}
              />
            ))}
          </div>
        )}
      </div>

      <div className="flex items-center justify-between px-4 py-2">
        <div className="system-sm-semibold-uppercase text-text-secondary">
          {t(($) => $[`${i18nPrefix}.timeout.title`], { ns: 'workflow' })}
        </div>
        <TimeoutInput
          timeout={inputs.timeout}
          unit={inputs.timeout_unit}
          onChange={handleTimeoutChange}
          readonly={readOnly}
        />
      </div>

      <Split />
      <OutputVars collapsed={structuredOutputCollapsed} onCollapse={setStructuredOutputCollapsed}>
        {inputs.inputs.map((input) => (
          <VarItem
            key={input.output_variable_name}
            name={input.output_variable_name}
            type={getOutputVarType(input)}
            description={t(($) => $[`${i18nPrefix}.output.formInput`], { ns: 'workflow' })}
          />
        ))}
        <VarItem
          name="__action_id"
          type="string"
          description={t(($) => $[`${i18nPrefix}.output.actionId`], { ns: 'workflow' })}
        />
        <VarItem
          name="__action_value"
          type="string"
          description={t(($) => $[`${i18nPrefix}.output.actionValue`], { ns: 'workflow' })}
        />
        <VarItem
          name="__rendered_content"
          type="string"
          description={t(($) => $[`${i18nPrefix}.output.renderedContent`], { ns: 'workflow' })}
        />
      </OutputVars>
    </>
  )
}

export default HumanInputSharedPanelSections
