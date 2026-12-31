import type { Tool } from '@/app/components/tools/types'
import type { FormInputSchema } from '@/app/components/workflow/nodes/_base/components/form-input-item.helpers'
import type { ResourceVarInputs } from '@/app/components/workflow/nodes/_base/types'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import { isToolSettingShowOnSatisfied } from '@/app/components/plugins/plugin-detail-panel/tool-selector/utils/show-on'
import { ToolFormItem } from './item'

type Props = {
  staticSchema?: boolean
  readOnly: boolean
  nodeId: string
  schema: FormInputSchema[]
  value: ResourceVarInputs
  siblingValues?: Record<string, unknown>
  onChange: (value: ResourceVarInputs) => void
  onOpen?: (index: number) => void
  currentTool?: Tool
  currentProvider?: ToolWithProvider
  showManageInputField?: boolean
  onManageInputField?: () => void
  extraParams?: Record<string, any>
}

const ToolForm = ({
  readOnly,
  staticSchema = false,
  nodeId,
  schema,
  value,
  siblingValues,
  onChange,
  currentTool,
  currentProvider,
  showManageInputField,
  onManageInputField,
  extraParams,
}: Props) => {
  const visibleSchemas = schema.filter((s) => isToolSettingShowOnSatisfied(s.show_on, value))

  return (
    <div className="space-y-1">
      {visibleSchemas.map((formSchema) => (
        <ToolFormItem
          key={formSchema.variable}
          readOnly={readOnly}
          staticSchema={staticSchema}
          nodeId={nodeId}
          schema={formSchema}
          value={value}
          siblingValues={siblingValues}
          onChange={onChange}
          currentTool={currentTool}
          currentProvider={currentProvider}
          showManageInputField={showManageInputField}
          onManageInputField={onManageInputField}
          extraParams={extraParams}
          providerType={staticSchema ? undefined : 'tool'}
        />
      ))}
    </div>
  )
}
export default ToolForm
