import type { IntentErrorPolicy, IntentExecutionMode, IntentExecutorNodeType } from './types'
import type { NodePanelProps, ValueSelector, Var } from '@/app/components/workflow/types'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { Switch } from '@langgenius/dify-ui/switch'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { memo, useCallback } from 'react'
import { useNodeDataUpdate } from '@/app/components/workflow/hooks/use-node-data-update'
import { useNodesReadOnly } from '@/app/components/workflow/hooks/use-workflow'
import Field from '@/app/components/workflow/nodes/_base/components/field'
import Split from '@/app/components/workflow/nodes/_base/components/split'
import VarReferencePicker from '@/app/components/workflow/nodes/_base/components/variable/var-reference-picker'
import { VarType } from '@/app/components/workflow/types'

const EXECUTION_MODE_OPTIONS: { value: IntentExecutionMode; label: string }[] = [
  { value: 'execute', label: 'Execute Tool Calls' },
  { value: 'reject_all', label: 'Record Rejection (HITL Denied Branch)' },
]

const ERROR_POLICY_OPTIONS: { value: IntentErrorPolicy; label: string }[] = [
  { value: 'return_to_model', label: 'Return Error to Model (Self-Correct)' },
  { value: 'fail_node', label: 'Fail Workflow Node' },
]

const IntentExecutorPanel = ({ id, data }: NodePanelProps<IntentExecutorNodeType>) => {
  const { handleNodeDataUpdateWithSyncDraft } = useNodeDataUpdate()
  const { nodesReadOnly: readOnly } = useNodesReadOnly()

  const updateData = useCallback(
    (patch: Partial<IntentExecutorNodeType>) => {
      handleNodeDataUpdateWithSyncDraft({ id, data: patch })
    },
    [handleNodeDataUpdateWithSyncDraft, id],
  )

  const filterToolCallsVar = useCallback(
    (varPayload: Var) => varPayload.type === VarType.arrayObject,
    [],
  )

  const handleToolCallsVarChange = useCallback(
    (value: ValueSelector | string) => {
      const selector = Array.isArray(value) && value.length > 0 ? value : null
      updateData({ tool_calls_selector: selector })
    },
    [updateData],
  )

  const executionMode = data.execution_mode ?? 'execute'
  const errorPolicy = data.error_policy ?? 'return_to_model'
  const selectedMode = EXECUTION_MODE_OPTIONS.find((item) => item.value === executionMode)
  const selectedErrorPolicy = ERROR_POLICY_OPTIONS.find((item) => item.value === errorPolicy)

  return (
    <div className="mt-2">
      <div className="space-y-4 px-4 pb-4">
        <Field
          title="Tool Calls"
          tooltip="Select the upstream Agent LLM's tool_calls array (or leave unset to auto-read pending calls from the enclosing Agent Loop context)."
        >
          <VarReferencePicker
            readonly={readOnly}
            nodeId={id}
            isShowNodeName
            value={data.tool_calls_selector ?? []}
            onChange={handleToolCallsVarChange}
            filterVar={filterToolCallsVar}
            placeholder="Select LLM tool_calls variable..."
          />
        </Field>

        <Field title="Execution Mode">
          <Select<IntentExecutionMode>
            disabled={readOnly}
            value={executionMode}
            onValueChange={(nextMode) => {
              if (nextMode) updateData({ execution_mode: nextMode })
            }}
          >
            <SelectLabel className="sr-only">Execution Mode</SelectLabel>
            <SelectTrigger>
              <SelectValue>{selectedMode?.label}</SelectValue>
              <SelectIcon />
            </SelectTrigger>
            <SelectContent>
              {EXECUTION_MODE_OPTIONS.map((opt) => (
                <SelectItem key={opt.value} value={opt.value}>
                  <SelectItemText>{opt.label}</SelectItemText>
                  <SelectItemIndicator />
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>

        {executionMode === 'reject_all' && (
          <Field title="Rejection Reason Template">
            <Textarea
              id={`ie-reject-${id}`}
              disabled={readOnly}
              size="sm"
              rows={2}
              value={data.rejection_reason_template ?? ''}
              onValueChange={(value) => updateData({ rejection_reason_template: value })}
            />
          </Field>
        )}

        <Field title="Tool Error Policy">
          <Select<IntentErrorPolicy>
            disabled={readOnly}
            value={errorPolicy}
            onValueChange={(nextPolicy) => {
              if (nextPolicy) updateData({ error_policy: nextPolicy })
            }}
          >
            <SelectLabel className="sr-only">Tool Error Policy</SelectLabel>
            <SelectTrigger>
              <SelectValue>{selectedErrorPolicy?.label}</SelectValue>
              <SelectIcon />
            </SelectTrigger>
            <SelectContent>
              {ERROR_POLICY_OPTIONS.map((opt) => (
                <SelectItem key={opt.value} value={opt.value}>
                  <SelectItemText>{opt.label}</SelectItemText>
                  <SelectItemIndicator />
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
      </div>

      <Split />

      <div className="space-y-3 px-4 py-3">
        <Field
          title="Use Enclosing Agent Loop Toolset"
          tooltip="Share pinned tool registrations from the parent Agent Loop."
          operations={
            <Switch
              disabled={readOnly}
              size="md"
              checked={data.use_enclosing_toolset !== false}
              onCheckedChange={(checked) => updateData({ use_enclosing_toolset: checked })}
            />
          }
        />

        <Field
          title="Auto-Append Results to Context"
          tooltip="Maintains strict tool_call_id pairing and prefix cache order in the Agent Loop context."
          operations={
            <Switch
              disabled={readOnly}
              size="md"
              checked={data.auto_append_context !== false}
              onCheckedChange={(checked) => updateData({ auto_append_context: checked })}
            />
          }
        />
      </div>
    </div>
  )
}

export default memo(IntentExecutorPanel)
