import type {
  ApiProviderSchemaType,
  ToolParameterForm,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type {
  CustomCollectionBackend,
  WorkflowToolProviderParameter,
  WorkflowToolProviderRequest,
} from '../types'

// The custom tool editor keeps `schema_type` as a free string until a schema is parsed;
// the backend validates the value.
const toSchemaType = (schemaType: string) => schemaType as ApiProviderSchemaType

// The workflow tool editor keeps parameter forms as select values; the backend validates them.
const toWorkflowToolParameters = (parameters: WorkflowToolProviderParameter[]) =>
  parameters.map((parameter) => ({
    ...parameter,
    form: parameter.form as ToolParameterForm,
  }))

export const toCustomCollectionCreateBody = (collection: CustomCollectionBackend) => ({
  ...collection,
  schema_type: toSchemaType(collection.schema_type),
})

export const toCustomCollectionUpdateBody = (collection: CustomCollectionBackend) => ({
  ...collection,
  // A collection that was not renamed keeps its current name as the original one.
  original_provider: collection.original_provider ?? collection.provider,
  schema_type: toSchemaType(collection.schema_type),
})

export const toWorkflowToolCreateBody = (
  payload: WorkflowToolProviderRequest & { workflow_app_id: string },
) => ({
  ...payload,
  parameters: toWorkflowToolParameters(payload.parameters),
})

export const toWorkflowToolUpdateBody = (
  payload: WorkflowToolProviderRequest &
    Partial<{
      workflow_app_id: string
      workflow_tool_id: string
    }>,
) => {
  const { workflow_tool_id } = payload
  if (!workflow_tool_id) throw new Error('workflow_tool_id is required to update a workflow tool')
  return {
    ...payload,
    workflow_tool_id,
    parameters: toWorkflowToolParameters(payload.parameters),
  }
}
