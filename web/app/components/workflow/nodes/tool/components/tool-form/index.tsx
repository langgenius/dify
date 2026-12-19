'use client'
import type { Tool } from '@/app/components/tools/types'
import type { FormInputSchema } from '@/app/components/workflow/nodes/_base/components/form-input-item.helpers'
import type { ResourceVarInputs } from '@/app/components/workflow/nodes/_base/types'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import { useCallback, useEffect, useMemo, useRef } from 'react'
import { isToolSettingShowOnSatisfied } from '@/app/components/plugins/plugin-detail-panel/tool-selector/utils/show-on'
import { applyResetOnChange } from '@/app/components/tools/utils/reset-on-change'
import { resetToolSettingFieldValue } from '@/app/components/tools/utils/to-form-schema'
import { ToolFormItem } from './item'

type Props = {
  staticSchema?: boolean
  readOnly: boolean
  nodeId: string
  schema: FormInputSchema[]
  value: ResourceVarInputs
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
  onChange,
  currentTool,
  currentProvider,
  showManageInputField,
  onManageInputField,
  extraParams,
}: Props) => {
  const handleChange = useCallback(
    (nextValue: ResourceVarInputs) => {
      onChange(
        applyResetOnChange({
          schemas: schema,
          previousValue: value,
          nextValue,
          getResetValue: resetToolSettingFieldValue,
        }),
      )
    },
    [onChange, schema, value],
  )

  const visibleSchemas = useMemo(
    () => schema.filter((s) => isToolSettingShowOnSatisfied(s.show_on, value)),
    [schema, value],
  )

  const schemaVarsKey = useMemo(() => schema.map((s) => s.variable).join('\0'), [schema])
  const previousVisibilityRef = useRef<{ schemaKey: string; visible: Set<string> } | null>(null)

  useEffect(() => {
    const currentVisible = new Set(visibleSchemas.map((s) => s.variable))
    const previous = previousVisibilityRef.current
    previousVisibilityRef.current = { schemaKey: schemaVarsKey, visible: currentVisible }
    if (!previous || previous.schemaKey !== schemaVarsKey) return
    const patch: ResourceVarInputs = {}
    for (const s of schema) {
      const variable = s.variable
      const wasVisible = previous.visible.has(variable)
      const nowVisible = currentVisible.has(variable)
      if (wasVisible && !nowVisible) patch[variable] = resetToolSettingFieldValue(s)
    }
    if (Object.keys(patch).length > 0) handleChange({ ...value, ...patch })
  }, [visibleSchemas, schema, schemaVarsKey, value, handleChange])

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
          onChange={handleChange}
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
