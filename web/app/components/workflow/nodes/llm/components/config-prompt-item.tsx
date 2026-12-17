'use client'
import type { SelectorParam } from 'i18next'
import type { ModelConfig, Node, NodeOutPutVar, PromptItem, Variable } from '../../../types'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { memo, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import Editor from '@/app/components/workflow/nodes/_base/components/prompt/editor'
import TypeSelector from '@/app/components/workflow/nodes/_base/components/selector'
import { PromptRole } from '@/models/debug'
import { useWorkflowStore } from '../../../store/workflow'
import { EditionType } from '../../../types'

const roleDescriptionSelectors: Record<PromptRole, SelectorParam<'workflowModels'>> = {
  [PromptRole.system]: ($) => $['nodes.llm.roleDescription.system'],
  [PromptRole.user]: ($) => $['nodes.llm.roleDescription.user'],
  [PromptRole.assistant]: ($) => $['nodes.llm.roleDescription.assistant'],
}

type Props = {
  instanceId: string
  className?: string
  headerClassName?: string
  canNotChooseSystemRole?: boolean
  readOnly: boolean
  id: string
  nodeId: string
  canRemove: boolean
  isChatModel: boolean
  isChatApp: boolean
  payload: PromptItem
  onChange: (id: string, change: Partial<PromptItem>, itemWithoutId?: PromptItem) => void
  onRemove: (id: string) => void
  isShowContext: boolean
  hasSetBlockStatus: {
    context: boolean
    history: boolean
    query: boolean
  }
  availableVars: NodeOutPutVar[]
  availableNodes: Node[]
  varList: Variable[]
  handleAddVariable: (payload: Variable) => void
  modelConfig?: ModelConfig
}

const roleOptions = [
  {
    label: 'system',
    value: PromptRole.system,
  },
  {
    label: 'user',
    value: PromptRole.user,
  },
  {
    label: 'assistant',
    value: PromptRole.assistant,
  },
]

const roleOptionsWithoutSystemRole = roleOptions.filter((item) => item.value !== PromptRole.system)

const ConfigPromptItem = ({
  instanceId,
  className,
  headerClassName,
  canNotChooseSystemRole,
  readOnly,
  id,
  nodeId,
  canRemove,
  isChatModel,
  isChatApp,
  payload,
  onChange,
  onRemove,
  isShowContext,
  hasSetBlockStatus,
  availableVars,
  availableNodes,
  varList,
  handleAddVariable,
  modelConfig,
}: Props) => {
  const { t } = useTranslation(['workflow', 'workflowModels'])
  const roleDescription = payload.role
    ? t(roleDescriptionSelectors[payload.role], { ns: 'workflowModels' })
    : undefined
  const workflowStore = useWorkflowStore()
  const { setControlPromptEditorRerenderKey } = workflowStore.getState()
  const rerenderTimeout = useTimeout()
  const itemWithoutId = payload.id ? undefined : payload
  const isJinja = payload.edition_type === EditionType.jinja2

  const handleRoleChange = useCallback(
    (role: PromptRole) => onChange(id, { role }, itemWithoutId),
    [id, itemWithoutId, onChange],
  )
  const handlePromptChange = useCallback(
    (text: string) => onChange(id, isJinja ? { jinja2_text: text } : { text }, itemWithoutId),
    [id, isJinja, itemWithoutId, onChange],
  )
  const handleEditionTypeChange = useCallback(
    (edition_type: EditionType) => onChange(id, { edition_type }, itemWithoutId),
    [id, itemWithoutId, onChange],
  )
  const handleRemove = useCallback(() => onRemove(id), [id, onRemove])

  const handleGenerated = useCallback(
    (prompt: string) => {
      handlePromptChange(prompt)
      rerenderTimeout.start(0, () => setControlPromptEditorRerenderKey(Date.now()))
    },
    [handlePromptChange, rerenderTimeout, setControlPromptEditorRerenderKey],
  )

  return (
    <Editor
      className={className}
      headerClassName={headerClassName}
      instanceId={instanceId}
      key={instanceId}
      title={
        <div className="relative inset-s-1 flex items-center">
          {payload.role === PromptRole.system ? (
            <div className="relative -inset-s-1 text-xs font-semibold text-text-secondary uppercase">
              SYSTEM
            </div>
          ) : (
            <TypeSelector
              value={payload.role}
              allOptions={roleOptions}
              options={canNotChooseSystemRole ? roleOptionsWithoutSystemRole : roleOptions}
              onChange={handleRoleChange}
              triggerClassName="text-xs font-semibold text-text-secondary uppercase"
              itemClassName="text-[13px] font-medium text-text-secondary"
            />
          )}

          {roleDescription && payload.role && (
            <Infotip>
              <InfotipTrigger aria-label={payload.role} />
              <InfotipContent aria-label={payload.role} className="w-45">
                {roleDescription}
              </InfotipContent>
            </Infotip>
          )}
        </div>
      }
      value={isJinja ? payload.jinja2_text || '' : payload.text}
      onChange={handlePromptChange}
      readOnly={readOnly}
      showRemove={canRemove}
      onRemove={handleRemove}
      isChatModel={isChatModel}
      isChatApp={isChatApp}
      isShowContext={isShowContext}
      hasSetBlockStatus={hasSetBlockStatus}
      nodesOutputVars={availableVars}
      availableNodes={availableNodes}
      nodeId={nodeId}
      editorId={id}
      isSupportPromptGenerator
      onGenerated={handleGenerated}
      modelConfig={modelConfig}
      isSupportJinja
      editionType={payload.edition_type}
      onEditionTypeChange={handleEditionTypeChange}
      varList={varList}
      handleAddVariable={handleAddVariable}
      isSupportFileVar
    />
  )
}
export default memo(ConfigPromptItem)
