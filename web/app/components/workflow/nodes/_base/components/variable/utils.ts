import type { SchemaDefinitionItemResponse } from '@dify/contracts/api/console/spec/types.gen'
import type { TFunction } from 'i18next'
import type { CodeNodeType } from '../../../code/types'
import type { DocExtractorNodeType } from '../../../document-extractor/types'
import type { IterationNodeType } from '../../../iteration/types'
import type { ListFilterNodeType } from '../../../list-operator/types'
import type { StructuredOutput } from '../../../llm/types'
import type { LoopNodeType } from '../../../loop/types'
import type { ParameterExtractorNodeType } from '../../../parameter-extractor/types'
import type { ToolNodeType } from '../../../tool/types'
import type { AgentV2NodeType } from '@/app/components/workflow/nodes/agent-v2/types'
import type { AgentNodeType } from '@/app/components/workflow/nodes/agent/types'
import type { DataSourceNodeType } from '@/app/components/workflow/nodes/data-source/types'
import type { HumanInputNodeType } from '@/app/components/workflow/nodes/human-input/types'
import type { Field as StructField } from '@/app/components/workflow/nodes/llm/types'
import type { StartNodeType } from '@/app/components/workflow/nodes/start/types'
import type { PluginTriggerNodeType } from '@/app/components/workflow/nodes/trigger-plugin/types'
import type { WebhookTriggerNodeType } from '@/app/components/workflow/nodes/trigger-webhook/types'
import type { VariableAssignerNodeType } from '@/app/components/workflow/nodes/variable-assigner/types'
import type {
  ConversationVariable,
  EnvironmentVariable,
  Node,
  NodeOutPutVar,
  ValueSelector,
  Var,
  WorkflowPluginCatalogs,
} from '@/app/components/workflow/types'
import type { ExternalAgentWorkflowPreviewNodeData } from '@/features/agent-v2/external-agent/workflow-preview/types'
import type { RAGPipelineVariable } from '@/models/pipeline'
import { produce } from 'immer'
import {
  AGENT_OUTPUT_STRUCT,
  FILE_STRUCT,
  getGlobalVars,
  HTTP_REQUEST_OUTPUT_STRUCT,
  HUMAN_INPUT_OUTPUT_STRUCT,
  KNOWLEDGE_RETRIEVAL_OUTPUT_STRUCT,
  LLM_OUTPUT_STRUCT,
  PARAMETER_EXTRACTOR_COMMON_STRUCT,
  QUESTION_CLASSIFIER_OUTPUT_STRUCT,
  SUPPORT_OUTPUT_VARS_NODE,
  TEMPLATE_TRANSFORM_OUTPUT_STRUCT,
  TOOL_OUTPUT_STRUCT,
} from '@/app/components/workflow/constants'
import {
  getAgentV2OutputVars,
  getDeclaredOutputVarType,
} from '@/app/components/workflow/nodes/agent-v2/output-variables'
import { isAgentV2NodeData } from '@/app/components/workflow/nodes/agent-v2/types'
import DataSourceNodeDefault from '@/app/components/workflow/nodes/data-source/default'
import HumanInputV2NodeDefault from '@/app/components/workflow/nodes/human-input-v2/default'
import { isHumanInputV2NodeData } from '@/app/components/workflow/nodes/human-input-v2/types'
import HumanInputNodeDefault from '@/app/components/workflow/nodes/human-input/default'
import ToolNodeDefault from '@/app/components/workflow/nodes/tool/default'
import { resolveVarType } from '@/app/components/workflow/nodes/tool/output-schema-utils'
import PluginTriggerNodeDefault from '@/app/components/workflow/nodes/trigger-plugin/default'
import { BlockEnum, InputVarType, VarType } from '@/app/components/workflow/types'
import { getExternalAgentDeclaredOutputs } from '@/features/agent-v2/external-agent/workflow-preview/defaults'
import { isExternalAgentWorkflowPreviewData } from '@/features/agent-v2/external-agent/workflow-preview/types'
import { OUTPUT_FILE_SUB_VARIABLES } from '../../../constants'
import { KNOWLEDGE_RETRIEVAL_V2_OUTPUT_STRUCT } from '../../../knowledge-retrieval-v2/constants'
import { Type } from '../../../llm/types'
import {
  isConversationVar,
  isENV,
  isGlobalVar,
  isRagVariableVar,
  isSpecialVar,
  isSystemVar,
} from './var-prefix'
import { inputVarTypeToVarType, structFieldToVarType } from './var-type'

type WorkflowTranslate = TFunction<['workflow']>

const hasValidChildren = (children: any): boolean => {
  return (
    children &&
    ((Array.isArray(children) && children.length > 0) ||
      (!Array.isArray(children) &&
        Object.keys((children as StructuredOutput)?.schema?.properties || {}).length > 0))
  )
}

const findExceptVarInStructuredProperties = (
  properties: Record<string, StructField>,
  filterVar: (payload: Var, selector: ValueSelector) => boolean,
): Record<string, StructField> => {
  const res = produce(properties, (draft) => {
    Object.keys(properties).forEach((key) => {
      const item = properties[key]
      const isObj = item!.type === Type.object

      if (
        !isObj &&
        !filterVar(
          {
            variable: key,
            type: structFieldToVarType(item),
          },
          [key],
        )
      ) {
        delete properties[key]
        return
      }
      if (item!.type === Type.object && item!.properties) {
        item!.properties = findExceptVarInStructuredProperties(item!.properties, filterVar)
      }
    })
    return draft
  })
  return res
}

const findExceptVarInStructuredOutput = (
  structuredOutput: StructuredOutput,
  filterVar: (payload: Var, selector: ValueSelector) => boolean,
): StructuredOutput => {
  const res = produce(structuredOutput, (draft) => {
    const properties = draft.schema.properties
    Object.keys(properties).forEach((key) => {
      const item = properties[key]
      const isObj = item!.type === Type.object
      if (
        !isObj &&
        !filterVar(
          {
            variable: key,
            type: structFieldToVarType(item),
          },
          [key],
        )
      ) {
        delete properties[key]
        return
      }
      if (item!.type === Type.object && item!.properties) {
        item!.properties = findExceptVarInStructuredProperties(item!.properties, filterVar)
      }
    })
    return draft
  })
  return res
}

const findExceptVarInObject = (
  obj: any,
  filterVar: (payload: Var, selector: ValueSelector) => boolean,
  value_selector: ValueSelector,
  isFile?: boolean,
): Var => {
  const { children } = obj
  const isStructuredOutput = !!(children as StructuredOutput)?.schema?.properties

  let childrenResult: Var[] | StructuredOutput | undefined

  if (isStructuredOutput) {
    childrenResult = findExceptVarInStructuredOutput(children, filterVar)
  } else if (Array.isArray(children)) {
    childrenResult = children
      .map((item: Var) => {
        const { children: itemChildren } = item
        const currSelector = [...value_selector, item.variable]

        if (!itemChildren) {
          return {
            item,
            filteredObj: null,
            passesFilter: filterVar(item, currSelector),
          }
        }

        const filteredObj = findExceptVarInObject(item, filterVar, currSelector, false)
        const itemHasValidChildren = hasValidChildren(filteredObj.children)

        let passesFilter
        if ((item.type === VarType.object || item.type === VarType.file) && itemChildren) {
          passesFilter = itemHasValidChildren || filterVar(item, currSelector)
        } else {
          passesFilter = itemHasValidChildren
        }

        return {
          item,
          filteredObj,
          passesFilter,
        }
      })
      .filter(({ passesFilter }) => passesFilter)
      .map(({ item, filteredObj }) => {
        const { children: itemChildren } = item
        if (!itemChildren || !filteredObj) return item

        return {
          ...item,
          children: filteredObj.children,
        }
      })
  } else {
    childrenResult = []
  }

  const res: Var = {
    variable: obj.variable,
    type: isFile ? VarType.file : VarType.object,
    children: childrenResult,
    schemaType: obj.schemaType,
  }

  return res
}

const getExternalAgentOutputVars = (data: {
  agent_declared_outputs?: ExternalAgentWorkflowPreviewNodeData['agent_declared_outputs']
}): Var[] =>
  getExternalAgentDeclaredOutputs(data.agent_declared_outputs).map((output) => ({
    variable: output.name,
    type: getDeclaredOutputVarType(output),
  }))

const formatItem = (
  item: any,
  isChatflow: boolean,
  filterVar: (payload: Var, selector: ValueSelector) => boolean,
  allPluginInfoList: WorkflowPluginCatalogs,
  ragVars?: Var[],
  schemaTypeDefinitions: SchemaDefinitionItemResponse[] = [],
): NodeOutPutVar => {
  const { id, data } = item

  const res: NodeOutPutVar = {
    nodeId: id,
    title: data.title,
    vars: [],
  }
  switch (data.type) {
    case BlockEnum.Start: {
      const { variables } = data as StartNodeType
      res.vars = variables.map((v) => {
        const type = inputVarTypeToVarType(v.type)
        const varRes: Var = {
          variable: v.variable,
          type,
          isParagraph: v.type === InputVarType.paragraph,
          isSelect: v.type === InputVarType.select,
          options: v.options,
          required: v.required,
        }
        try {
          if (type === VarType.object && v.json_schema) {
            varRes.children = {
              schema: typeof v.json_schema === 'string' ? JSON.parse(v.json_schema) : v.json_schema,
            }
          }
        } catch (error) {
          console.error('Error formatting variable:', error)
        }

        return varRes
      })
      if (isChatflow) {
        res.vars.push({
          variable: 'sys.query',
          type: VarType.string,
        })
      }
      res.vars.push({
        variable: 'sys.files',
        type: VarType.arrayFile,
      })
      break
    }

    case BlockEnum.TriggerWebhook: {
      const { variables = [] } = data as WebhookTriggerNodeType
      res.vars = variables.map((v) => {
        const type = v.value_type || VarType.string
        const varRes: Var = {
          variable: v.variable,
          type,
          isParagraph: false,
          isSelect: false,
          options: v.options,
          required: v.required,
        }
        return varRes
      })

      break
    }

    case BlockEnum.LLM: {
      res.vars = [...LLM_OUTPUT_STRUCT]
      if ((data as LLMNodeType).use_loop_context || (data as LLMNodeType).use_loop_tools) {
        res.vars.push(
          { variable: 'tool_calls', type: VarType.arrayObject },
          { variable: 'tool_calls_summary', type: VarType.string },
          { variable: 'has_tool_calls', type: VarType.boolean },
          { variable: 'requires_approval', type: VarType.boolean },
          { variable: 'finish_reason', type: VarType.string },
        )
      }
      if (
        data.structured_output_enabled &&
        data.structured_output?.schema?.properties &&
        Object.keys(data.structured_output.schema.properties).length > 0
      ) {
        res.vars.push({
          variable: 'structured_output',
          type: VarType.object,
          children: data.structured_output,
        })
      }

      break
    }
    case BlockEnum.KnowledgeRetrieval: {
      res.vars = KNOWLEDGE_RETRIEVAL_OUTPUT_STRUCT
      break
    }
    case BlockEnum.KnowledgeRetrievalV2: {
      res.vars = KNOWLEDGE_RETRIEVAL_V2_OUTPUT_STRUCT
      break
    }

    case BlockEnum.Code: {
      const { outputs } = data as CodeNodeType
      res.vars = outputs
        ? Object.keys(outputs).map((key) => {
            return {
              variable: key,
              type: outputs[key]!.type,
            }
          })
        : []
      break
    }

    case BlockEnum.TemplateTransform: {
      res.vars = TEMPLATE_TRANSFORM_OUTPUT_STRUCT
      break
    }

    case BlockEnum.QuestionClassifier: {
      res.vars = QUESTION_CLASSIFIER_OUTPUT_STRUCT
      break
    }

    case BlockEnum.HttpRequest: {
      res.vars = HTTP_REQUEST_OUTPUT_STRUCT
      break
    }

    case BlockEnum.VariableAssigner: {
      const { output_type, advanced_settings } = data as VariableAssignerNodeType
      const isGroup = !!advanced_settings?.group_enabled
      if (!isGroup) {
        res.vars = [
          {
            variable: 'output',
            type: output_type,
          },
        ]
      } else {
        res.vars = advanced_settings?.groups.map((group) => {
          return {
            variable: group.group_name,
            type: VarType.object,
            children: [
              {
                variable: 'output',
                type: group.output_type,
              },
            ],
          }
        })
      }
      break
    }

    case BlockEnum.VariableAggregator: {
      const { output_type, advanced_settings } = data as VariableAssignerNodeType
      const isGroup = !!advanced_settings?.group_enabled
      if (!isGroup) {
        res.vars = [
          {
            variable: 'output',
            type: output_type,
          },
        ]
      } else {
        res.vars = advanced_settings?.groups.map((group) => {
          return {
            variable: group.group_name,
            type: VarType.object,
            children: [
              {
                variable: 'output',
                type: group.output_type,
              },
            ],
          }
        })
      }
      break
    }

    case BlockEnum.Tool: {
      const toolOutputVars =
        ToolNodeDefault.getOutputVars?.(data as ToolNodeType, allPluginInfoList, [], {
          schemaTypeDefinitions,
        }) || []
      res.vars = toolOutputVars
      break
    }

    case BlockEnum.ParameterExtractor: {
      res.vars = [
        ...((data as ParameterExtractorNodeType).parameters || []).map((p) => {
          return {
            variable: p.name,
            type: p.type as unknown as VarType,
          }
        }),
        ...PARAMETER_EXTRACTOR_COMMON_STRUCT,
      ]
      break
    }

    case BlockEnum.Iteration: {
      res.vars = [
        {
          variable: 'output',
          type: (data as IterationNodeType).output_type || VarType.arrayString,
        },
      ]
      break
    }

    case BlockEnum.Loop: {
      const { loop_variables } = data as LoopNodeType
      res.isLoop = true
      res.vars =
        loop_variables?.map((v) => {
          return {
            variable: v.label,
            type: v.var_type,
            isLoopVariable: true,
            nodeId: res.nodeId,
          }
        }) || []

      break
    }

    case BlockEnum.AgentLoop: {
      res.isLoop = true
      res.vars = [
        { variable: 'text', type: VarType.string },
        { variable: 'steps', type: VarType.number },
        { variable: 'messages', type: VarType.arrayObject },
        { variable: 'estimated_tokens', type: VarType.number },
        { variable: 'context_epoch', type: VarType.number },
        { variable: 'step_index', type: VarType.number },
        { variable: 'token_utilization', type: VarType.number },
        { variable: 'last_assistant_text', type: VarType.string },
        { variable: 'pending_tool_calls', type: VarType.arrayObject },
      ]
      break
    }

    case BlockEnum.IntentExecutor: {
      res.vars = [
        { variable: 'results', type: VarType.arrayObject },
        { variable: 'files', type: VarType.arrayFile },
        { variable: 'all_succeeded', type: VarType.boolean },
        { variable: 'executed_count', type: VarType.number },
        { variable: 'tool_messages', type: VarType.arrayObject },
      ]
      break
    }

    case BlockEnum.DocExtractor: {
      res.vars = [
        {
          variable: 'text',
          type: (data as DocExtractorNodeType).is_array_file ? VarType.arrayString : VarType.string,
        },
      ]
      break
    }

    case BlockEnum.ListFilter: {
      if (!(data as ListFilterNodeType).var_type) break

      res.vars = [
        {
          variable: 'result',
          type: (data as ListFilterNodeType).var_type,
        },
        {
          variable: 'first_record',
          type: (data as ListFilterNodeType).item_var_type,
        },
        {
          variable: 'last_record',
          type: (data as ListFilterNodeType).item_var_type,
        },
      ]
      break
    }

    case BlockEnum.Agent: {
      if (isExternalAgentWorkflowPreviewData(data)) {
        res.vars = getExternalAgentOutputVars(data)
        break
      }

      if (isAgentV2NodeData(data)) {
        res.vars = getAgentV2OutputVars(data)
        break
      }

      const payload = data as AgentNodeType
      const outputs: Var[] = []
      const properties = payload.output_schema?.properties
      if (properties && typeof properties === 'object' && !Array.isArray(properties)) {
        Object.entries(properties).forEach(([variable, output]: [string, unknown]) => {
          const schema =
            output && typeof output === 'object' && !Array.isArray(output) ? output : {}
          outputs.push({ variable, type: resolveVarType(schema).type })
        })
      }
      res.vars = [...outputs, ...TOOL_OUTPUT_STRUCT, ...AGENT_OUTPUT_STRUCT]
      break
    }

    case BlockEnum.AgentV2: {
      if (isExternalAgentWorkflowPreviewData(data)) {
        res.vars = getExternalAgentOutputVars(data)
        break
      }

      res.vars = getAgentV2OutputVars(data as AgentV2NodeType)
      break
    }

    case BlockEnum.DataSource: {
      const payload = data as DataSourceNodeType
      const dataSourceVars =
        DataSourceNodeDefault.getOutputVars?.(payload, allPluginInfoList, ragVars, {
          schemaTypeDefinitions,
        }) || []
      res.vars = dataSourceVars
      break
    }

    case BlockEnum.TriggerPlugin: {
      const outputSchema =
        PluginTriggerNodeDefault.getOutputVars?.(
          data as PluginTriggerNodeType,
          allPluginInfoList,
          [],
          { schemaTypeDefinitions },
        ) || []
      res.vars = outputSchema
      break
    }

    case BlockEnum.HumanInput: {
      const outputSchema = isHumanInputV2NodeData(data)
        ? HumanInputV2NodeDefault.getOutputVars?.(data, allPluginInfoList, [], {
            schemaTypeDefinitions,
          }) || []
        : HumanInputNodeDefault.getOutputVars?.(data as HumanInputNodeType, allPluginInfoList, [], {
            schemaTypeDefinitions,
          }) || []
      res.vars = [...outputSchema, ...HUMAN_INPUT_OUTPUT_STRUCT]
      break
    }

    case 'env': {
      res.vars = data.envList
        .filter((env: EnvironmentVariable) => env.value_type !== 'llm')
        .map((env: EnvironmentVariable) => {
          return {
            variable: `env.${env.name}`,
            type: env.value_type,
            description: env.description,
          }
        }) as Var[]
      break
    }

    case 'conversation': {
      res.vars = data.chatVarList.map((chatVar: ConversationVariable) => {
        return {
          variable: `conversation.${chatVar.name}`,
          type: chatVar.value_type,
          description: chatVar.description,
        }
      }) as Var[]
      break
    }

    case 'global': {
      res.vars = data.globalVarList
      break
    }

    case 'rag': {
      res.vars = data.ragVariables.map((ragVar: RAGPipelineVariable) => {
        return {
          variable: `rag.shared.${ragVar.variable}`,
          type: inputVarTypeToVarType(ragVar.type),
          des: ragVar.label,
          isRagVariable: true,
        }
      }) as Var[]
      break
    }
  }

  const { error_strategy } = data

  if (error_strategy) {
    res.vars = [
      ...res.vars,
      {
        variable: 'error_message',
        type: VarType.string,
        isException: true,
      },
      {
        variable: 'error_type',
        type: VarType.string,
        isException: true,
      },
    ]
  }

  const selector = [id]
  res.vars = res.vars
    .filter((v) => {
      const isCurrentMatched = filterVar(
        v,
        (() => {
          const variableArr = v.variable.split('.')
          const [first] = variableArr
          if (isSpecialVar(first!)) return variableArr

          return [...selector, ...variableArr]
        })(),
      )
      if (isCurrentMatched) return true

      const isFile = v.type === VarType.file
      const children = (() => {
        if (isFile) {
          return OUTPUT_FILE_SUB_VARIABLES.map((key) => {
            const def = FILE_STRUCT.find((c) => c.variable === key)
            return {
              variable: key,
              type: def?.type || VarType.string,
            }
          })
        }
        return v.children
      })()
      if (!children) return false

      const obj = findExceptVarInObject(
        isFile ? { ...v, children } : v,
        filterVar,
        selector,
        isFile,
      )
      return hasValidChildren(obj?.children)
    })
    .map((v) => {
      const isFile = v.type === VarType.file
      const { children } = (() => {
        if (isFile) {
          return {
            children: OUTPUT_FILE_SUB_VARIABLES.map((key) => {
              const def = FILE_STRUCT.find((c) => c.variable === key)
              return {
                variable: key,
                type: def?.type || VarType.string,
              }
            }),
          }
        }
        return v
      })()

      if (!children) return v

      return findExceptVarInObject(isFile ? { ...v, children } : v, filterVar, selector, isFile)
    })

  return res
}

export const removeFileVars = (nodeWithVars: NodeOutPutVar[]) => {
  return nodeWithVars
    .map((item) => {
      return {
        ...item,
        vars: item.vars.filter((v) => v.type !== VarType.file && v.type !== VarType.arrayFile),
      }
    })
    .filter((item) => item.vars.length > 0)
}

export const toNodeOutputVars = (
  nodes: any[],
  isChatflow: boolean,
  filterVar = (_payload: Var, _selector: ValueSelector) => true,
  environmentVariables: EnvironmentVariable[] = [],
  conversationVariables: ConversationVariable[] = [],
  ragVariables: RAGPipelineVariable[] = [],
  allPluginInfoList: WorkflowPluginCatalogs,
  schemaTypeDefinitions?: SchemaDefinitionItemResponse[],
): NodeOutPutVar[] => {
  // ENV_NODE data format
  const ENV_NODE = {
    id: 'env',
    data: {
      title: 'ENVIRONMENT',
      type: 'env',
      envList: environmentVariables,
    },
  }
  // CHAT_VAR_NODE data format
  const CHAT_VAR_NODE = {
    id: 'conversation',
    data: {
      title: 'CONVERSATION',
      type: 'conversation',
      chatVarList: conversationVariables,
    },
  }
  // GLOBAL_VAR_NODE data format
  const GLOBAL_VAR_NODE = {
    id: 'global',
    data: {
      title: 'SYSTEM',
      type: 'global',
      globalVarList: getGlobalVars(isChatflow),
    },
  }
  // RAG_PIPELINE_NODE data format
  const RAG_PIPELINE_NODE = {
    id: 'rag',
    data: {
      title: 'SHARED INPUTS',
      type: 'rag',
      ragVariables: ragVariables.filter(
        (ragVariable) => ragVariable.belong_to_node_id === 'shared',
      ),
    },
  }
  // Sort nodes in reverse chronological order (most recent first)
  const sortedNodes = [...nodes].sort((a, b) => {
    if (a.data.type === BlockEnum.Start) return 1
    if (b.data.type === BlockEnum.Start) return -1
    if (a.data.type === 'env') return 1
    if (b.data.type === 'env') return -1
    if (a.data.type === 'conversation') return 1
    if (b.data.type === 'conversation') return -1
    if (a.data.type === 'global') return 1
    if (b.data.type === 'global') return -1
    // sort nodes by x position
    return (b.position?.x || 0) - (a.position?.x || 0)
  })

  const res = [
    ...sortedNodes.filter((node) => SUPPORT_OUTPUT_VARS_NODE.includes(node?.data?.type)),
    ...(environmentVariables.length > 0 ? [ENV_NODE] : []),
    ...(isChatflow && conversationVariables.length > 0 ? [CHAT_VAR_NODE] : []),
    GLOBAL_VAR_NODE,
    ...(RAG_PIPELINE_NODE.data.ragVariables.length > 0 ? [RAG_PIPELINE_NODE] : []),
  ]
    .map((node) => {
      let ragVariablesInDataSource: RAGPipelineVariable[] = []
      if (node.data.type === BlockEnum.DataSource) {
        ragVariablesInDataSource = ragVariables.filter(
          (ragVariable) => ragVariable.belong_to_node_id === node.id,
        )
      }
      return {
        ...formatItem(
          node,
          isChatflow,
          filterVar,
          allPluginInfoList,
          ragVariablesInDataSource.map((ragVariable: RAGPipelineVariable) => {
            return {
              variable: `rag.${node.id}.${ragVariable.variable}`,
              type: inputVarTypeToVarType(ragVariable.type),
              description: ragVariable.label,
              isRagVariable: true,
            } as Var
          }),
          schemaTypeDefinitions,
        ),
        isStartNode: node.data.type === BlockEnum.Start,
      }
    })
    .filter((item) => item.vars.length > 0)
  return res
}

const getIterationItemType = ({
  valueSelector,
  beforeNodesOutputVars,
}: {
  valueSelector: ValueSelector
  beforeNodesOutputVars: NodeOutPutVar[]
}): VarType => {
  const outputVarNodeId = valueSelector[0]
  const isSystem = isSystemVar(valueSelector)
  const isChatVar = isConversationVar(valueSelector)

  const targetVar = isSystem
    ? beforeNodesOutputVars.find((v) => v.isStartNode)
    : beforeNodesOutputVars.find((v) => v.nodeId === outputVarNodeId)

  if (!targetVar) return VarType.string

  let arrayType: VarType = VarType.string

  let curr: any = targetVar.vars
  if (isSystem || isChatVar) {
    arrayType = curr.find((v: any) => v.variable === valueSelector.join('.'))?.type
  } else {
    for (let i = 1; i < valueSelector.length; i++) {
      const key = valueSelector[i]
      const isLast = i === valueSelector.length - 1
      curr = Array.isArray(curr) ? curr.find((v) => v.variable === key) : []

      if (isLast) arrayType = curr?.type
      else if (curr?.type === VarType.object || curr?.type === VarType.file) {
        const children: Var['children'] = curr.children
        if (children && !Array.isArray(children)) {
          let field: StructField | undefined = children.schema
          for (const property of valueSelector.slice(i + 1)) field = field?.properties?.[property]
          arrayType = structFieldToVarType(field)
          break
        }
        curr = children ?? []
      }
    }
  }

  switch (arrayType) {
    case VarType.arrayString:
      return VarType.string
    case VarType.arrayNumber:
      return VarType.number
    case VarType.arrayBoolean:
      return VarType.boolean
    case VarType.arrayObject:
      return VarType.object
    case VarType.array:
      return VarType.arrayObject // Use more specific type instead of any
    case VarType.arrayFile:
      return VarType.file
    default:
      return VarType.string
  }
}

const getLoopItemType = ({
  valueSelector,
  beforeNodesOutputVars,
}: {
  valueSelector: ValueSelector
  beforeNodesOutputVars: NodeOutPutVar[]
}): VarType => {
  const outputVarNodeId = valueSelector[0]
  const isSystem = isSystemVar(valueSelector)

  const targetVar = isSystem
    ? beforeNodesOutputVars.find((v) => v.isStartNode)
    : beforeNodesOutputVars.find((v) => v.nodeId === outputVarNodeId)
  if (!targetVar) return VarType.string

  let arrayType: VarType = VarType.string

  let curr: any = targetVar.vars
  if (isSystem) {
    arrayType = curr.find((v: any) => v.variable === valueSelector.join('.'))?.type
  } else {
    valueSelector.slice(1).forEach((key, i) => {
      const isLast = i === valueSelector.length - 2
      curr = curr?.find((v: any) => v.variable === key)
      if (isLast) {
        arrayType = curr?.type
      } else {
        if (curr?.type === VarType.object || curr?.type === VarType.file) curr = curr.children
      }
    })
  }

  switch (arrayType) {
    case VarType.arrayString:
      return VarType.string
    case VarType.arrayNumber:
      return VarType.number
    case VarType.arrayObject:
      return VarType.object
    case VarType.arrayBoolean:
      return VarType.boolean
    case VarType.array:
      return VarType.any
    case VarType.arrayFile:
      return VarType.file
    default:
      return VarType.string
  }
}

export const getVarType = ({
  parentNode,
  valueSelector,
  isIterationItem,
  isLoopItem,
  availableNodes,
  isChatflow,
  isConstant,
  environmentVariables = [],
  conversationVariables = [],
  ragVariables = [],
  allPluginInfoList,
  schemaTypeDefinitions,
  preferSchemaType,
}: {
  valueSelector: ValueSelector
  parentNode?: Node | null
  isIterationItem?: boolean
  isLoopItem?: boolean
  availableNodes: any[]
  isChatflow: boolean
  isConstant?: boolean
  environmentVariables?: EnvironmentVariable[]
  conversationVariables?: ConversationVariable[]
  ragVariables?: RAGPipelineVariable[]
  allPluginInfoList: WorkflowPluginCatalogs
  schemaTypeDefinitions?: SchemaDefinitionItemResponse[]
  preferSchemaType?: boolean
}): VarType => {
  if (isConstant) return VarType.string

  const beforeNodesOutputVars = toNodeOutputVars(
    availableNodes,
    isChatflow,
    undefined,
    environmentVariables,
    conversationVariables,
    ragVariables,
    allPluginInfoList,
    schemaTypeDefinitions,
  )

  const isIterationInnerVar = parentNode?.data.type === BlockEnum.Iteration
  if (isIterationItem) {
    return getIterationItemType({
      valueSelector,
      beforeNodesOutputVars,
    })
  }
  if (isIterationInnerVar) {
    if (valueSelector[1] === 'item') {
      const itemType = getIterationItemType({
        valueSelector: (parentNode?.data as any)?.iterator_selector || [],
        beforeNodesOutputVars,
      })
      return itemType
    }
    if (valueSelector[1] === 'index') return VarType.number
  }

  const isLoopInnerVar =
    parentNode?.data.type === BlockEnum.Loop || parentNode?.data.type === BlockEnum.AgentLoop
  if (isLoopItem) {
    return getLoopItemType({
      valueSelector,
      beforeNodesOutputVars,
    })
  }
  if (isLoopInnerVar) {
    if (valueSelector[1] === 'item') {
      const itemType = getLoopItemType({
        valueSelector: (parentNode?.data as any)?.iterator_selector || [],
        beforeNodesOutputVars,
      })
      return itemType
    }
    if (valueSelector[1] === 'index') return VarType.number
  }

  const isGlobal = isGlobalVar(valueSelector)
  const isInStartNodeSysVar = isSystemVar(valueSelector) && !isGlobal
  const isEnv = isENV(valueSelector)
  const isChatVar = isConversationVar(valueSelector)
  const isSharedRagVariable = isRagVariableVar(valueSelector) && valueSelector[1] === 'shared'
  const isInNodeRagVariable = isRagVariableVar(valueSelector) && valueSelector[1] !== 'shared'

  const startNode = availableNodes.find((node: any) => {
    return node?.data.type === BlockEnum.Start
  })

  const targetVarNodeId = (() => {
    if (isInStartNodeSysVar) return startNode?.id
    if (isGlobal) return 'global'
    if (isInNodeRagVariable) return valueSelector[1]
    return valueSelector[0]
  })()
  const targetVar = beforeNodesOutputVars.find((v) => v.nodeId === targetVarNodeId)

  if (!targetVar) return VarType.string

  let type: VarType = VarType.string
  let curr: any = targetVar.vars

  if (isInStartNodeSysVar || isEnv || isChatVar || isSharedRagVariable || isGlobal) {
    return curr.find((v: any) => v.variable === valueSelector.join('.'))?.type
  } else {
    const targetVar = curr.find((v: any) => {
      if (isInNodeRagVariable) return v.variable === valueSelector.join('.')
      return v.variable === valueSelector[1]
    })
    if (!targetVar) return VarType.string

    if (isInNodeRagVariable) return targetVar.type

    const isStructuredOutputVar = !!targetVar.children?.schema?.properties
    if (isStructuredOutputVar) {
      if (valueSelector.length === 2) {
        // root
        return preferSchemaType && targetVar.schemaType ? targetVar.schemaType : VarType.object
      }
      let currProperties = targetVar.children.schema
      valueSelector.slice(2).forEach((key, i) => {
        const isLast = i === valueSelector.length - 3
        if (!currProperties) return

        currProperties = currProperties.properties?.[key]
        if (isLast) {
          type =
            preferSchemaType && currProperties?.schemaType
              ? (currProperties.schemaType as VarType)
              : structFieldToVarType(currProperties)
        }
      })
      return type
    }

    valueSelector.slice(1).forEach((key, i) => {
      const isLast = i === valueSelector.length - 2
      if (Array.isArray(curr)) curr = curr?.find((v: any) => v.variable === key)

      if (isLast) {
        type = preferSchemaType && curr?.schemaType ? curr?.schemaType : curr?.type
      } else {
        if (curr?.type === VarType.object || curr?.type === VarType.file) curr = curr.children
      }
    })
    return type
  }
}

// node output vars + parent inner vars(if in iteration or other wrap node)
export const toNodeAvailableVars = ({
  parentNode,
  t,
  beforeNodes,
  isChatflow,
  environmentVariables,
  conversationVariables,
  ragVariables,
  filterVar,
  allPluginInfoList,
  schemaTypeDefinitions,
}: {
  parentNode?: Node | null
  t?: WorkflowTranslate
  // to get those nodes output vars
  beforeNodes: Node[]
  isChatflow: boolean
  // env
  environmentVariables?: EnvironmentVariable[]
  // chat var
  conversationVariables?: ConversationVariable[]
  // rag variables
  ragVariables?: RAGPipelineVariable[]
  filterVar: (payload: Var, selector: ValueSelector) => boolean
  allPluginInfoList: WorkflowPluginCatalogs
  schemaTypeDefinitions?: SchemaDefinitionItemResponse[]
}): NodeOutPutVar[] => {
  const beforeNodesOutputVars = toNodeOutputVars(
    beforeNodes,
    isChatflow,
    filterVar,
    environmentVariables,
    conversationVariables,
    ragVariables,
    allPluginInfoList,
    schemaTypeDefinitions,
  )
  const isInIteration = parentNode?.data.type === BlockEnum.Iteration
  if (isInIteration) {
    const iterationNode: any = parentNode
    const itemType = getVarType({
      parentNode: iterationNode,
      isIterationItem: true,
      valueSelector: iterationNode?.data.iterator_selector || [],
      availableNodes: beforeNodes,
      isChatflow,
      environmentVariables,
      conversationVariables,
      allPluginInfoList,
      schemaTypeDefinitions,
    })
    const itemChildren =
      itemType === VarType.file
        ? {
            children: OUTPUT_FILE_SUB_VARIABLES.map((key) => {
              return {
                variable: key,
                type: key === 'size' ? VarType.number : VarType.string,
              }
            }),
          }
        : {}
    const iterationVar = {
      nodeId: iterationNode?.id,
      title: t!(($) => $['nodes.iteration.currentIteration'], { ns: 'workflow' }),
      vars: [
        {
          variable: 'item',
          type: itemType,
          ...itemChildren,
        },
        {
          variable: 'index',
          type: VarType.number,
        },
      ],
    }
    const iterationIndex = beforeNodesOutputVars.findIndex((v) => v.nodeId === iterationNode?.id)
    if (iterationIndex > -1) beforeNodesOutputVars.splice(iterationIndex, 1)
    beforeNodesOutputVars.unshift(iterationVar)
  }
  return beforeNodesOutputVars
}
