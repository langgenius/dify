import type { ToolNodeType } from './types'
import type { NodePanelProps } from '@/app/components/workflow/types'
import { useAtomValue } from 'jotai'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { editorResourceKindAtom } from '@/app/components/workflow/editor-resource/state'
import OutputVars, { VarItem } from '@/app/components/workflow/nodes/_base/components/output-vars'
import StructureOutputItem from '@/app/components/workflow/nodes/_base/components/variable/object-child-tree-panel/show'
import { useStore } from '@/app/components/workflow/store/workflow'
import { wrapStructuredVarItem } from '@/app/components/workflow/utils/tool'
import Split from '../_base/components/split'
import { getMatchedSchemaType } from '../_base/components/variable/match-schema-type'
import useMatchSchemaType from '../_base/components/variable/use-match-schema-type'
import { getToolAuthorizationTab } from './authorization-config'
import ToolForm from './components/tool-form'
import useConfig from './hooks/use-config'

const i18nPrefix = 'nodes.tool'

const Panel = ({ id, data }: NodePanelProps<ToolNodeType>) => {
  const { t } = useTranslation(['workflow'] as const)
  const {
    readOnly,
    inputs,
    toolInputVarSchema,
    setInputVar,
    toolSettingSchema,
    toolSettingValue,
    setToolSettingValue,
    currCollection,
    isShowAuthBtn,
    isLoading,
    outputSchema,
    hasObjectOutput,
    currTool,
  } = useConfig(id, data)

  const [collapsed, setCollapsed] = useState(false)
  const resourceKind = useAtomValue(editorResourceKindAtom)
  const setShowInputFieldPanel = useStore((s) => s.setShowInputFieldPanel)
  const { schemaTypeDefinitions } = useMatchSchemaType()
  // Option dependencies can cross sections, but each form must only save its own fields.
  const dynamicOptionInputs = { ...inputs.tool_parameters, ...toolSettingValue }
  const workspaceAuth = getToolAuthorizationTab(inputs) === 'workspace-auth'
  const showToolForm = !isShowAuthBtn || !workspaceAuth
  const formProvider =
    workspaceAuth && inputs.credential_id && currCollection
      ? { ...currCollection, credential_id: inputs.credential_id }
      : currCollection

  if (isLoading) {
    return (
      <div className="flex h-50 items-center justify-center">
        <LoadingPlaceholder />
      </div>
    )
  }

  return (
    <div className="pt-2">
      {showToolForm && (
        <div className="relative">
          {toolInputVarSchema.length > 0 && (
            <div className="px-4">
              <ToolForm
                readOnly={readOnly}
                nodeId={id}
                schema={toolInputVarSchema as any}
                value={inputs.tool_parameters}
                onChange={setInputVar}
                currentProvider={formProvider}
                dynamicOptionInputs={dynamicOptionInputs}
                currentTool={currTool}
                showManageInputField={resourceKind === 'knowledge-pipeline'}
                onManageInputField={() => setShowInputFieldPanel?.(true)}
              />
            </div>
          )}

          {toolInputVarSchema.length > 0 && toolSettingSchema.length > 0 && (
            <Split className="mt-1" />
          )}

          {toolSettingSchema.length > 0 && (
            <>
              <OutputVars
                title={t(($) => $[`${i18nPrefix}.settings`], { ns: 'workflow' })}
                collapsed={collapsed}
                onCollapse={setCollapsed}
              >
                <ToolForm
                  readOnly={readOnly}
                  nodeId={id}
                  schema={toolSettingSchema as any}
                  value={toolSettingValue}
                  onChange={setToolSettingValue}
                  currentProvider={formProvider}
                  dynamicOptionInputs={dynamicOptionInputs}
                  currentTool={currTool}
                />
              </OutputVars>
              <Split />
            </>
          )}
        </div>
      )}

      <div>
        <OutputVars>
          <>
            <VarItem
              name="text"
              type="string"
              description={t(($) => $[`${i18nPrefix}.outputVars.text`], { ns: 'workflow' })}
              isIndent={hasObjectOutput}
            />
            <VarItem
              name="files"
              type="array[file]"
              description={t(($) => $[`${i18nPrefix}.outputVars.files.title`], { ns: 'workflow' })}
              isIndent={hasObjectOutput}
            />
            <VarItem
              name="json"
              type="array[object]"
              description={t(($) => $[`${i18nPrefix}.outputVars.json`], { ns: 'workflow' })}
              isIndent={hasObjectOutput}
            />
            {outputSchema.map((outputItem) => {
              const schemaType = getMatchedSchemaType(outputItem.value, schemaTypeDefinitions)
              // TODO empty object type always match `qa_structured` schema type
              return (
                <div key={outputItem.name}>
                  {outputItem.value?.type === 'object' ? (
                    <StructureOutputItem
                      rootClassName="code-sm-semibold text-text-secondary"
                      payload={wrapStructuredVarItem(outputItem, schemaType)}
                    />
                  ) : (
                    <VarItem
                      name={outputItem.name}
                      type={`${outputItem.type.toLocaleLowerCase()}${schemaType ? ` (${schemaType})` : ''}`}
                      description={outputItem.description}
                      isIndent={hasObjectOutput}
                    />
                  )}
                </div>
              )
            })}
          </>
        </OutputVars>
      </div>
    </div>
  )
}

export default Panel
