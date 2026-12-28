import type { AnswerNodeType } from '../../../answer/types'
import type { CodeNodeType } from '../../../code/types'
import type { EndNodeType } from '../../../end/types'
import type { BodyPayload, HttpNodeType } from '../../../http/types'
import type { IfElseNodeType } from '../../../if-else/types'
import type { IterationNodeType } from '../../../iteration/types'
import type { KnowledgeRetrievalV2NodeType } from '../../../knowledge-retrieval-v2/types'
import type { KnowledgeRetrievalNodeType } from '../../../knowledge-retrieval/types'
import type { ListFilterNodeType } from '../../../list-operator/types'
import type { LLMNodeType } from '../../../llm/types'
import type { LoopNodeType } from '../../../loop/types'
import type { ParameterExtractorNodeType } from '../../../parameter-extractor/types'
import type { QuestionClassifierNodeType } from '../../../question-classifier/types'
import type { TemplateTransformNodeType } from '../../../template-transform/types'
import type { ToolNodeType } from '../../../tool/types'
import type { AgentV2NodeType } from '@/app/components/workflow/nodes/agent-v2/types'
import type { AgentNodeType } from '@/app/components/workflow/nodes/agent/types'
import type { DataSourceNodeType } from '@/app/components/workflow/nodes/data-source/types'
import type { HumanInputNodeType } from '@/app/components/workflow/nodes/human-input/types'
import type { CaseItem, Condition } from '@/app/components/workflow/nodes/if-else/types'
import type { VariableAssignerNodeType } from '@/app/components/workflow/nodes/variable-assigner/types'
import type {
  CommonNodeType,
  Node,
  PromptItem,
  ValueSelector,
} from '@/app/components/workflow/types'
import { uniq } from 'es-toolkit/array'
import { produce } from 'immer'
import { VarKindType } from '@/app/components/workflow/nodes/_base/types'
import { isAgentV2NodeData } from '@/app/components/workflow/nodes/agent-v2/types'
import { isHumanInputV2NodeData } from '@/app/components/workflow/nodes/human-input-v2/types'
import { DeliveryMethodType } from '@/app/components/workflow/nodes/human-input/types'
import { comparisonOperatorNotRequireValue } from '@/app/components/workflow/nodes/if-else/utils'
import { BlockEnum, InputVarType } from '@/app/components/workflow/types'
import { VAR_REGEX } from '@/config'
import {
  getKnowledgeRetrievalV2MetadataValueTexts,
  replaceKnowledgeRetrievalV2MetadataVar,
} from '../../../knowledge-retrieval-v2/metadata-filtering'

type ExternalAgentNodeData = CommonNodeType & {
  agent_node_kind: 'external_a2a'
  version: '2'
  agent_task?: string
}

const isExternalAgentNodeData = (data: CommonNodeType): data is ExternalAgentNodeData => {
  const payload = data as { agent_node_kind?: string; version?: string }
  return (
    (data.type === BlockEnum.Agent || data.type === BlockEnum.AgentV2) &&
    payload.agent_node_kind === 'external_a2a' &&
    payload.version === '2'
  )
}

export const getNodeInfoById = <T extends { id: string }>(
  nodes: readonly T[] | undefined | null,
  id: string,
): T | undefined => {
  if (!Array.isArray(nodes)) return undefined
  return nodes.find((node) => node.id === id)
}

export const matchNotSystemVars = (prompts: string[]) => {
  if (!prompts) return []

  const allVars: string[] = []
  prompts.forEach((prompt) => {
    VAR_REGEX.lastIndex = 0
    if (typeof prompt !== 'string') return
    allVars.push(...(prompt.match(VAR_REGEX) || []))
  })
  const uniqVars = uniq(allVars).map((v) => v.replaceAll('{{#', '').replace('#}}', '').split('.'))
  return uniqVars
}

const getHttpBodyUsedVars = (payload: HttpNodeType): ValueSelector[] => {
  const bodyData = payload.body?.data
  if (typeof bodyData === 'string') return matchNotSystemVars([bodyData])
  if (!Array.isArray(bodyData)) return []

  const bodyTextVars = matchNotSystemVars(bodyData.map((item) => item.value || ''))
  const bodyFileVars = bodyData.flatMap((item) =>
    Array.isArray(item.file) && item.file.length > 0 ? [item.file] : [],
  )
  return [...bodyTextVars, ...bodyFileVars]
}

const replaceOldVarInText = (text: string, oldVar: ValueSelector, newVar: ValueSelector) => {
  if (!text || typeof text !== 'string') return text

  if (!newVar || newVar.length === 0) return text

  return text.replaceAll(`{{#${oldVar.join('.')}#}}`, `{{#${newVar.join('.')}#}}`)
}

const getPromptItemTexts = (prompt: PromptItem): string[] => {
  const texts = [prompt.text]
  if (prompt.jinja2_text) texts.push(prompt.jinja2_text)
  return texts.filter((text): text is string => !!text)
}

const replaceOldVarInPromptItem = (
  prompt: PromptItem,
  oldVar: ValueSelector,
  newVar: ValueSelector,
): PromptItem => ({
  ...prompt,
  text: replaceOldVarInText(prompt.text, oldVar, newVar),
  ...(prompt.jinja2_text !== undefined
    ? { jinja2_text: replaceOldVarInText(prompt.jinja2_text, oldVar, newVar) }
    : {}),
})

/** Include saved references for rename/delete/copy; execution excludes inactive settings. */
export const getNodeUsedVars = (node: Node, { forExecution = false } = {}): ValueSelector[] => {
  const { data } = node
  const { type } = data
  let res: ValueSelector[] = []
  switch (type) {
    case BlockEnum.End: {
      res = (data as EndNodeType).outputs?.map((output) => {
        return output.value_selector
      })
      break
    }
    case BlockEnum.Answer: {
      res = matchNotSystemVars([(data as AnswerNodeType).answer])
      break
    }
    case BlockEnum.LLM: {
      const payload = data as LLMNodeType
      const isChatModel = payload.model?.mode === 'chat'
      let prompts: string[] = []
      if (isChatModel) {
        prompts = (payload.prompt_template as PromptItem[])?.flatMap(getPromptItemTexts) || []
        if (payload.memory?.query_prompt_template)
          prompts.push(payload.memory.query_prompt_template)
      } else {
        prompts = getPromptItemTexts(payload.prompt_template as PromptItem)
      }

      const inputVars: ValueSelector[] = matchNotSystemVars(prompts)
      const contextVar = (data as LLMNodeType).context?.variable_selector
        ? [(data as LLMNodeType).context?.variable_selector]
        : []
      const modelSelector = payload.model_selector?.[0] === 'env' ? [payload.model_selector] : []
      res = [...inputVars, ...contextVar, ...modelSelector]
      break
    }
    case BlockEnum.KnowledgeRetrieval: {
      const { query_variable_selector, query_attachment_selector = [] } =
        data as KnowledgeRetrievalNodeType
      res = [query_variable_selector, query_attachment_selector]
      break
    }
    case BlockEnum.KnowledgeRetrievalV2: {
      const payload = data as KnowledgeRetrievalV2NodeType
      const { query_variable_selector, query_attachment_selector = [] } = payload
      res = [
        query_variable_selector,
        query_attachment_selector,
        ...matchNotSystemVars(getKnowledgeRetrievalV2MetadataValueTexts(payload)),
      ]
      break
    }
    case BlockEnum.IfElse: {
      res = []
      res.push(
        ...((data as IfElseNodeType).cases || [])
          .flatMap((c) => c.conditions || [])
          .flatMap((c) => {
            const selectors: ValueSelector[] = []
            if (c.variable_selector) selectors.push(c.variable_selector)
            // Handle sub-variable conditions
            if (c.sub_variable_condition && c.sub_variable_condition.conditions) {
              selectors.push(
                ...c.sub_variable_condition.conditions
                  .map((subC) => subC.variable_selector || [])
                  .filter((sel) => sel.length > 0),
              )
            }
            return selectors
          }),
      )
      break
    }
    case BlockEnum.Code: {
      res = (data as CodeNodeType).variables?.map((v) => {
        return v.value_selector
      })
      break
    }
    case BlockEnum.TemplateTransform: {
      res = (data as TemplateTransformNodeType).variables?.map((v) => {
        return v.value_selector
      })
      break
    }
    case BlockEnum.QuestionClassifier: {
      const payload = data as QuestionClassifierNodeType
      res = [payload.query_variable_selector]
      const varInInstructions = matchNotSystemVars([payload.instruction || ''])
      res.push(...varInInstructions)

      const classes = payload.classes.map((c) => c.name)
      res.push(...matchNotSystemVars(classes))
      break
    }
    case BlockEnum.HttpRequest: {
      const payload = data as HttpNodeType
      res = matchNotSystemVars([payload.url, payload.headers, payload.params])
      res.push(...getHttpBodyUsedVars(payload))
      break
    }
    case BlockEnum.Tool: {
      const payload = data as ToolNodeType
      const mixVars = matchNotSystemVars(
        Object.keys(payload.tool_parameters)
          ?.filter((key) => payload.tool_parameters[key]!.type === VarKindType.mixed)
          .map((key) => payload.tool_parameters[key]!.value as string),
      )
      const vars =
        Object.keys(payload.tool_parameters)
          .filter((key) => payload.tool_parameters[key]!.type === VarKindType.variable)
          .map((key) => payload.tool_parameters[key]!.value as ValueSelector) || []
      res = [...mixVars, ...vars]
      break
    }
    case BlockEnum.Agent: {
      if (isExternalAgentNodeData(data)) {
        res = matchNotSystemVars([data.agent_task || ''])
        break
      }

      if (isAgentV2NodeData(data)) {
        const payload = data
        res = matchNotSystemVars([
          payload.agent_task || '',
          ...(!forExecution || payload.agent_output_routes?.enabled
            ? (payload.agent_output_routes?.routes?.map((route) => route.name ?? '') ?? [])
            : []),
        ])
        break
      }

      const payload = data as AgentNodeType
      const valueSelectors: ValueSelector[] = []
      if (!payload.agent_parameters) break

      Object.keys(payload.agent_parameters || {}).forEach((key) => {
        const { value } = payload.agent_parameters![key]!
        if (typeof value === 'string') valueSelectors.push(...matchNotSystemVars([value]))
      })
      res = valueSelectors
      break
    }
    case BlockEnum.AgentV2: {
      const payload = data as AgentV2NodeType
      res = matchNotSystemVars([
        payload.agent_task || '',
        ...(!forExecution || payload.agent_output_routes?.enabled
          ? (payload.agent_output_routes?.routes?.map((route) => route.name ?? '') ?? [])
          : []),
      ])
      break
    }
    case BlockEnum.DataSource: {
      const payload = data as DataSourceNodeType
      const mixVars = matchNotSystemVars(
        Object.keys(payload.datasource_parameters)
          ?.filter((key) => payload.datasource_parameters[key]!.type === VarKindType.mixed)
          .map((key) => payload.datasource_parameters[key]!.value as string),
      )
      const vars =
        Object.keys(payload.datasource_parameters)
          .filter((key) => payload.datasource_parameters[key]!.type === VarKindType.variable)
          .map((key) => payload.datasource_parameters[key]!.value as ValueSelector) || []
      res = [...mixVars, ...vars]
      break
    }

    case BlockEnum.VariableAssigner: {
      res = (data as VariableAssignerNodeType)?.variables
      break
    }

    case BlockEnum.VariableAggregator: {
      res = (data as VariableAssignerNodeType)?.variables
      break
    }

    case BlockEnum.ParameterExtractor: {
      const payload = data as ParameterExtractorNodeType
      res = [payload.query]
      const varInInstructions = matchNotSystemVars([payload.instruction || ''])
      res.push(...varInInstructions)
      break
    }

    case BlockEnum.Iteration: {
      const selector = (data as IterationNodeType).iterator_selector
      res = Array.isArray(selector) && selector.length > 0 ? [selector] : []
      break
    }

    case BlockEnum.Loop: {
      const payload = data as LoopNodeType
      res =
        payload.break_conditions?.map((c) => {
          return c.variable_selector || []
        }) || []
      break
    }

    case BlockEnum.ListFilter: {
      const payload = data as ListFilterNodeType
      const templates: string[] = []
      if (!forExecution || payload.filter_by?.enabled) {
        templates.push(
          ...(payload.filter_by?.conditions || []).flatMap((condition) =>
            typeof condition.value === 'string' &&
            (!forExecution || !comparisonOperatorNotRequireValue(condition.comparison_operator))
              ? [condition.value]
              : [],
          ),
        )
      }
      if ((!forExecution || payload.extract_by?.enabled) && payload.extract_by?.serial)
        templates.push(payload.extract_by.serial)
      res = [payload.variable, ...matchNotSystemVars(templates)]
      break
    }

    case BlockEnum.HumanInput: {
      if (isHumanInputV2NodeData(data)) {
        const payload = data
        const dynamicRecipientSelectors = payload.recipients_spec.flatMap((recipient) =>
          recipient.type === 'dynamic_email' ? [recipient.selector] : [],
        )
        const inputSelectors = payload.inputs.flatMap((input) => {
          if (input.type === InputVarType.paragraph && input.default.type === 'variable')
            return [input.default.selector]
          if (input.type === InputVarType.select && input.option_source.type === 'variable')
            return [input.option_source.selector]
          return []
        })
        res = [
          ...matchNotSystemVars([
            payload.form_content,
            payload.message_template.subject,
            payload.message_template.body,
          ]),
          ...dynamicRecipientSelectors,
          ...inputSelectors,
        ]
        break
      }

      const payload = data as HumanInputNodeType
      const formContent = payload.form_content
      const mailTemplates = payload.delivery_methods.flatMap((method) => {
        if (method.type !== DeliveryMethodType.Email || !method.config) return []
        return [method.config.body]
      })
      const inputSelectors = payload.inputs.flatMap((input) => {
        if (input.type === InputVarType.paragraph && input.default.type === 'variable')
          return [input.default.selector]
        if (input.type === InputVarType.select && input.option_source.type === 'variable')
          return [input.option_source.selector]
        return []
      })
      res = [...matchNotSystemVars([formContent, ...mailTemplates]), ...inputSelectors]
      break
    }
    default:
      break
  }
  return (res || []).filter(
    (selector): selector is ValueSelector => Array.isArray(selector) && selector.length > 0,
  )
}

// can be used in iteration node
export const getNodeUsedVarPassToServerKey = (
  node: Node,
  valueSelector: ValueSelector,
): string | string[] => {
  const { data } = node
  const { type } = data
  let res: string | string[] = ''
  switch (type) {
    case BlockEnum.LLM: {
      const payload = data as LLMNodeType
      res = [`#${valueSelector.join('.')}#`]
      if (payload.context?.variable_selector.join('.') === valueSelector.join('.'))
        res.push('#context#')

      break
    }
    case BlockEnum.KnowledgeRetrieval: {
      res = 'query'
      break
    }
    case BlockEnum.KnowledgeRetrievalV2: {
      const payload = data as KnowledgeRetrievalV2NodeType
      const selectorKey = valueSelector.join('.')
      if (payload.query_variable_selector.join('.') === selectorKey) res = 'query'
      else if (payload.query_attachment_selector?.join('.') === selectorKey) res = 'queryAttachment'
      else res = `#${selectorKey}#`
      break
    }
    case BlockEnum.IfElse: {
      const findConditionInCases = (cases: CaseItem[]): Condition | undefined => {
        for (const caseItem of cases) {
          for (const condition of caseItem.conditions || []) {
            if (condition.variable_selector?.join('.') === valueSelector.join('.')) return condition

            if (condition.sub_variable_condition) {
              const found = findConditionInCases([condition.sub_variable_condition])
              if (found) return found
            }
          }
        }
        return undefined
      }
      const targetVar = findConditionInCases((data as IfElseNodeType).cases || [])
      if (targetVar) res = `#${valueSelector.join('.')}#`
      break
    }
    case BlockEnum.Code: {
      const targetVar = (data as CodeNodeType).variables?.find(
        (v) =>
          Array.isArray(v.value_selector) &&
          v.value_selector &&
          v.value_selector.join('.') === valueSelector.join('.'),
      )
      if (targetVar) res = targetVar.variable
      break
    }
    case BlockEnum.TemplateTransform: {
      const targetVar = (data as TemplateTransformNodeType).variables?.find(
        (v) =>
          Array.isArray(v.value_selector) &&
          v.value_selector &&
          v.value_selector.join('.') === valueSelector.join('.'),
      )
      if (targetVar) res = targetVar.variable
      break
    }
    case BlockEnum.QuestionClassifier: {
      res = 'query'
      break
    }
    case BlockEnum.HttpRequest: {
      res = `#${valueSelector.join('.')}#`
      break
    }

    case BlockEnum.Tool: {
      res = `#${valueSelector.join('.')}#`
      break
    }

    case BlockEnum.VariableAssigner: {
      res = `#${valueSelector.join('.')}#`
      break
    }

    case BlockEnum.VariableAggregator:
    case BlockEnum.ListFilter: {
      res = `#${valueSelector.join('.')}#`
      break
    }

    case BlockEnum.ParameterExtractor: {
      res = 'query'
      break
    }

    case BlockEnum.HumanInput: {
      res = `#${valueSelector.join('.')}#`
      break
    }
    default:
      break
  }
  return res
}

export const findUsedVarNodes = (varSelector: ValueSelector, availableNodes: Node[]): Node[] => {
  const res: Node[] = []
  availableNodes.forEach((node) => {
    const vars = getNodeUsedVars(node)
    if (vars.find((v) => v.join('.') === varSelector.join('.'))) res.push(node)
  })
  return res
}

export const updateNodeVars = (
  oldNode: Node,
  oldVarSelector: ValueSelector,
  newVarSelector: ValueSelector,
): Node => {
  const newNode = produce(oldNode, (draft) => {
    const { data } = draft
    const { type } = data

    switch (type) {
      case BlockEnum.End: {
        const payload = data as EndNodeType
        if (payload.outputs) {
          payload.outputs = payload.outputs.map((output) => {
            if (output.value_selector.join('.') === oldVarSelector.join('.'))
              output.value_selector = newVarSelector
            return output
          })
        }
        break
      }
      case BlockEnum.Answer: {
        const payload = data as AnswerNodeType
        payload.answer = replaceOldVarInText(payload.answer, oldVarSelector, newVarSelector)
        if (payload.variables) {
          payload.variables = payload.variables.map((v) => {
            if (v.value_selector.join('.') === oldVarSelector.join('.'))
              v.value_selector = newVarSelector
            return v
          })
        }
        break
      }
      case BlockEnum.LLM: {
        const payload = data as LLMNodeType
        const isChatModel = payload.model?.mode === 'chat'
        if (isChatModel) {
          payload.prompt_template = (payload.prompt_template as PromptItem[]).map((prompt) =>
            replaceOldVarInPromptItem(prompt, oldVarSelector, newVarSelector),
          )
          if (payload.memory?.query_prompt_template) {
            payload.memory.query_prompt_template = replaceOldVarInText(
              payload.memory.query_prompt_template,
              oldVarSelector,
              newVarSelector,
            )
          }
        } else {
          payload.prompt_template = replaceOldVarInPromptItem(
            payload.prompt_template as PromptItem,
            oldVarSelector,
            newVarSelector,
          )
        }
        if (payload.context?.variable_selector?.join('.') === oldVarSelector.join('.')) {
          payload.context.variable_selector = newVarSelector
        }
        if (
          payload.model_selector?.[0] === 'env' &&
          payload.model_selector.join('.') === oldVarSelector.join('.')
        )
          payload.model_selector = newVarSelector

        break
      }
      case BlockEnum.KnowledgeRetrieval: {
        const payload = data as KnowledgeRetrievalNodeType
        if (payload.query_variable_selector.join('.') === oldVarSelector.join('.'))
          payload.query_variable_selector = newVarSelector
        if (payload.query_attachment_selector?.join('.') === oldVarSelector.join('.'))
          payload.query_attachment_selector = newVarSelector
        break
      }
      case BlockEnum.KnowledgeRetrievalV2: {
        const payload = data as KnowledgeRetrievalV2NodeType
        if (payload.query_variable_selector.join('.') === oldVarSelector.join('.'))
          payload.query_variable_selector = newVarSelector
        if (payload.query_attachment_selector?.join('.') === oldVarSelector.join('.'))
          payload.query_attachment_selector = newVarSelector
        replaceKnowledgeRetrievalV2MetadataVar(payload, oldVarSelector, newVarSelector)
        break
      }
      case BlockEnum.IfElse: {
        const payload = data as IfElseNodeType
        if (payload.cases) {
          payload.cases = payload.cases.map((caseItem) => {
            if (caseItem.conditions) {
              caseItem.conditions = caseItem.conditions.map((c) => {
                if (c.variable_selector?.join('.') === oldVarSelector.join('.'))
                  c.variable_selector = newVarSelector
                // Handle sub-variable conditions
                if (c.sub_variable_condition && c.sub_variable_condition.conditions) {
                  c.sub_variable_condition.conditions = c.sub_variable_condition.conditions.map(
                    (subC) => {
                      if (subC.variable_selector?.join('.') === oldVarSelector.join('.')) {
                        subC.variable_selector = newVarSelector
                      }
                      return subC
                    },
                  )
                }
                return c
              })
            }
            return caseItem
          })
        }
        break
      }
      case BlockEnum.Code: {
        const payload = data as CodeNodeType
        if (payload.variables) {
          payload.variables = payload.variables.map((v) => {
            if (v.value_selector.join('.') === oldVarSelector.join('.'))
              v.value_selector = newVarSelector
            return v
          })
        }
        break
      }
      case BlockEnum.TemplateTransform: {
        const payload = data as TemplateTransformNodeType
        if (payload.variables) {
          payload.variables = payload.variables.map((v) => {
            if (v.value_selector.join('.') === oldVarSelector.join('.'))
              v.value_selector = newVarSelector
            return v
          })
        }
        break
      }
      case BlockEnum.QuestionClassifier: {
        const payload = data as QuestionClassifierNodeType
        if (payload.query_variable_selector.join('.') === oldVarSelector.join('.'))
          payload.query_variable_selector = newVarSelector
        payload.instruction = replaceOldVarInText(
          payload.instruction,
          oldVarSelector,
          newVarSelector,
        )
        payload.classes = payload.classes.map((topic) => ({
          ...topic,
          name: replaceOldVarInText(topic.name, oldVarSelector, newVarSelector),
        }))
        break
      }
      case BlockEnum.HttpRequest: {
        const payload = data as HttpNodeType
        payload.url = replaceOldVarInText(payload.url, oldVarSelector, newVarSelector)
        payload.headers = replaceOldVarInText(payload.headers, oldVarSelector, newVarSelector)
        payload.params = replaceOldVarInText(payload.params, oldVarSelector, newVarSelector)
        if (!payload.body) break
        if (typeof payload.body.data === 'string') {
          payload.body.data = replaceOldVarInText(payload.body.data, oldVarSelector, newVarSelector)
        } else if (Array.isArray(payload.body.data)) {
          payload.body.data = (payload.body.data as BodyPayload).map((d) => {
            return {
              ...d,
              value: replaceOldVarInText(d.value || '', oldVarSelector, newVarSelector),
              file:
                Array.isArray(d.file) && d.file.join('.') === oldVarSelector.join('.')
                  ? newVarSelector
                  : d.file,
            }
          })
        }
        break
      }
      case BlockEnum.Tool: {
        const payload = data as ToolNodeType
        const hasShouldRenameVar = Object.keys(payload.tool_parameters)?.filter(
          (key) => payload.tool_parameters[key]!.type !== VarKindType.constant,
        )
        if (hasShouldRenameVar) {
          Object.keys(payload.tool_parameters).forEach((key) => {
            const value = payload.tool_parameters[key]!
            const { type } = value
            if (
              type === VarKindType.variable &&
              Array.isArray(value.value) &&
              value.value.join('.') === oldVarSelector.join('.')
            ) {
              payload.tool_parameters[key] = {
                ...value,
                value: newVarSelector,
              }
            }

            if (type === VarKindType.mixed) {
              payload.tool_parameters[key] = {
                ...value,
                value: replaceOldVarInText(
                  payload.tool_parameters[key]!.value as string,
                  oldVarSelector,
                  newVarSelector,
                ),
              }
            }
          })
        }
        break
      }
      case BlockEnum.Agent: {
        if (isExternalAgentNodeData(data)) {
          data.agent_task = replaceOldVarInText(
            data.agent_task || '',
            oldVarSelector,
            newVarSelector,
          )
          break
        }

        if (isAgentV2NodeData(data)) {
          const payload = data
          payload.agent_task = replaceOldVarInText(
            payload.agent_task || '',
            oldVarSelector,
            newVarSelector,
          )
          payload.agent_output_routes?.routes?.forEach((route) => {
            route.name = replaceOldVarInText(route.name ?? '', oldVarSelector, newVarSelector)
          })
          break
        }

        const payload = data as AgentNodeType
        if (payload.agent_parameters) {
          Object.keys(payload.agent_parameters).forEach((key) => {
            const value = payload.agent_parameters![key]!
            const { type } = value

            if (
              type === VarKindType.variable &&
              Array.isArray(value.value) &&
              value.value.join('.') === oldVarSelector.join('.')
            ) {
              payload.agent_parameters![key] = {
                ...value,
                value: newVarSelector,
              }
            }

            if (type === VarKindType.mixed && typeof value.value === 'string') {
              payload.agent_parameters![key] = {
                ...value,
                value: replaceOldVarInText(value.value, oldVarSelector, newVarSelector),
              }
            }
          })
        }

        if (payload.memory?.query_prompt_template) {
          payload.memory.query_prompt_template = replaceOldVarInText(
            payload.memory.query_prompt_template,
            oldVarSelector,
            newVarSelector,
          )
        }
        break
      }
      case BlockEnum.AgentV2: {
        const payload = data as AgentV2NodeType
        payload.agent_task = replaceOldVarInText(
          payload.agent_task || '',
          oldVarSelector,
          newVarSelector,
        )
        payload.agent_output_routes?.routes?.forEach((route) => {
          route.name = replaceOldVarInText(route.name ?? '', oldVarSelector, newVarSelector)
        })
        break
      }
      case BlockEnum.DataSource: {
        const payload = data as DataSourceNodeType
        const hasShouldRenameVar = Object.keys(payload.datasource_parameters)?.filter(
          (key) => payload.datasource_parameters[key]!.type !== VarKindType.constant,
        )
        if (hasShouldRenameVar) {
          Object.keys(payload.datasource_parameters).forEach((key) => {
            const value = payload.datasource_parameters[key]!
            const { type } = value
            if (
              type === VarKindType.variable &&
              Array.isArray(value.value) &&
              value.value.join('.') === oldVarSelector.join('.')
            ) {
              payload.datasource_parameters[key] = {
                ...value,
                value: newVarSelector,
              }
            }

            if (type === VarKindType.mixed) {
              payload.datasource_parameters[key] = {
                ...value,
                value: replaceOldVarInText(
                  payload.datasource_parameters[key]!.value as string,
                  oldVarSelector,
                  newVarSelector,
                ),
              }
            }
          })
        }
        break
      }
      case BlockEnum.VariableAssigner: {
        const payload = data as VariableAssignerNodeType
        if (payload.variables) {
          payload.variables = payload.variables.map((v) => {
            if (v.join('.') === oldVarSelector.join('.')) v = newVarSelector
            return v
          })
        }
        break
      }

      case BlockEnum.VariableAggregator: {
        const payload = data as VariableAssignerNodeType
        if (payload.variables) {
          payload.variables = payload.variables.map((v) => {
            if (v.join('.') === oldVarSelector.join('.')) v = newVarSelector
            return v
          })
        }
        break
      }
      case BlockEnum.ParameterExtractor: {
        const payload = data as ParameterExtractorNodeType
        if (payload.query.join('.') === oldVarSelector.join('.')) payload.query = newVarSelector
        payload.instruction = replaceOldVarInText(
          payload.instruction,
          oldVarSelector,
          newVarSelector,
        )
        break
      }
      case BlockEnum.Iteration: {
        const payload = data as IterationNodeType
        if (payload.iterator_selector.join('.') === oldVarSelector.join('.'))
          payload.iterator_selector = newVarSelector

        break
      }
      case BlockEnum.Loop: {
        const payload = data as LoopNodeType
        if (payload.break_conditions) {
          payload.break_conditions = payload.break_conditions.map((c) => {
            if (c.variable_selector?.join('.') === oldVarSelector.join('.'))
              c.variable_selector = newVarSelector
            return c
          })
        }
        break
      }
      case BlockEnum.ListFilter: {
        const payload = data as ListFilterNodeType
        if (payload.variable.join('.') === oldVarSelector.join('.'))
          payload.variable = newVarSelector
        payload.filter_by.conditions = payload.filter_by.conditions.map((condition) => ({
          ...condition,
          value:
            typeof condition.value === 'string'
              ? replaceOldVarInText(condition.value, oldVarSelector, newVarSelector)
              : condition.value,
        }))
        if (payload.extract_by.serial)
          payload.extract_by.serial = replaceOldVarInText(
            payload.extract_by.serial,
            oldVarSelector,
            newVarSelector,
          )
        break
      }
      case BlockEnum.HumanInput: {
        if (isHumanInputV2NodeData(data)) {
          const payload = data
          payload.form_content = replaceOldVarInText(
            payload.form_content,
            oldVarSelector,
            newVarSelector,
          )
          payload.message_template.subject = replaceOldVarInText(
            payload.message_template.subject,
            oldVarSelector,
            newVarSelector,
          )
          payload.message_template.body = replaceOldVarInText(
            payload.message_template.body,
            oldVarSelector,
            newVarSelector,
          )
          payload.recipients_spec = payload.recipients_spec.map((recipient) => {
            if (
              recipient.type === 'dynamic_email' &&
              recipient.selector.join('.') === oldVarSelector.join('.')
            )
              return { ...recipient, selector: newVarSelector }
            return recipient
          })
          payload.inputs = payload.inputs.map((input) => {
            if (
              input.type === InputVarType.paragraph &&
              input.default.type === 'variable' &&
              input.default.selector.join('.') === oldVarSelector.join('.')
            )
              input.default.selector = newVarSelector
            if (
              input.type === InputVarType.select &&
              input.option_source.type === 'variable' &&
              input.option_source.selector.join('.') === oldVarSelector.join('.')
            )
              input.option_source.selector = newVarSelector
            return input
          })
          break
        }

        const payload = data as HumanInputNodeType
        payload.form_content = replaceOldVarInText(
          payload.form_content,
          oldVarSelector,
          newVarSelector,
        )
        payload.delivery_methods = payload.delivery_methods.map((method) => {
          if (method.type !== DeliveryMethodType.Email || !method.config) return method

          return {
            ...method,
            config: {
              ...method.config,
              body: replaceOldVarInText(method.config.body, oldVarSelector, newVarSelector),
            },
          }
        })
        payload.inputs = payload.inputs.map((input) => {
          if (
            input.type === InputVarType.paragraph &&
            input.default.type === 'variable' &&
            input.default.selector.join('.') === oldVarSelector.join('.')
          ) {
            input.default.selector = newVarSelector
          }
          if (
            input.type === InputVarType.select &&
            input.option_source.type === 'variable' &&
            input.option_source.selector.join('.') === oldVarSelector.join('.')
          ) {
            input.option_source.selector = newVarSelector
          }
          return input
        })
        break
      }
      default:
        break
    }
  })
  return newNode
}
