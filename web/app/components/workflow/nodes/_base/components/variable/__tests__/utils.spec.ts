import type { AgentV2NodeType } from '@/app/components/workflow/nodes/agent-v2/types'
import type { AgentNodeType } from '@/app/components/workflow/nodes/agent/types'
import type { AnswerNodeType } from '@/app/components/workflow/nodes/answer/types'
import type { DataSourceNodeType } from '@/app/components/workflow/nodes/data-source/types'
import type { HumanInputV2NodeType } from '@/app/components/workflow/nodes/human-input-v2/types'
import type { HumanInputNodeType } from '@/app/components/workflow/nodes/human-input/types'
import type { KnowledgeRetrievalV2NodeType } from '@/app/components/workflow/nodes/knowledge-retrieval-v2/types'
import type { ListFilterNodeType } from '@/app/components/workflow/nodes/list-operator/types'
import type { LLMNodeType } from '@/app/components/workflow/nodes/llm/types'
import type { EnvironmentVariable, Node, PromptItem } from '@/app/components/workflow/types'
import type { ExternalAgentWorkflowPreviewNodeData } from '@/features/agent-v2/external-agent/workflow-preview/types'
import { describe, expect, it } from 'vite-plus/test'
import { createDatasourceProvider } from '@/app/components/rag-pipeline/__tests__/datasource-fixtures'
import { DeliveryMethodType } from '@/app/components/workflow/nodes/human-input/types'
import {
  ComparisonOperator,
  LogicalOperator,
} from '@/app/components/workflow/nodes/knowledge-retrieval/types'
import { Type } from '@/app/components/workflow/nodes/llm/types'
import {
  BlockEnum,
  EditionType,
  InputVarType,
  PromptRole,
  VarType,
} from '@/app/components/workflow/types'
import { createExternalAgentWorkflowPreviewData } from '@/features/agent-v2/external-agent/workflow-preview/defaults'
import { createExternalAgentAsset } from '@/test/console/external-agents'
import {
  findUsedVarNodes,
  getNodeUsedVarPassToServerKey,
  getNodeUsedVars,
  updateNodeVars,
} from '../node-used-vars'
import { getVarType, toNodeAvailableVars } from '../utils'
import { structFieldToVarType } from '../var-type'

const createNode = <T>(data: Node<T>['data']): Node<T> => ({
  id: 'node-1',
  type: 'custom',
  position: { x: 0, y: 0 },
  data,
})

const createPromptItem = (overrides: Partial<PromptItem> = {}): PromptItem => ({
  role: PromptRole.user,
  text: '',
  ...overrides,
})

const createLLMNodeData = (promptTemplate: PromptItem[]): LLMNodeType => ({
  type: BlockEnum.LLM,
  title: 'LLM',
  desc: '',
  model: {
    provider: 'provider',
    name: 'model',
    mode: 'chat' as const,
    completion_params: {},
  },
  prompt_template: promptTemplate,
  context: {
    enabled: false,
    variable_selector: [],
  },
  vision: {
    enabled: false,
  },
})

describe('variable utils', () => {
  describe('toNodeAvailableVars', () => {
    it('exposes shared form and action outputs for Human Input v2', () => {
      const node = createNode<HumanInputV2NodeType>({
        type: BlockEnum.HumanInput,
        version: '2',
        title: 'Human Input v2',
        desc: '',
        recipients_spec: [{ type: 'initiator' }],
        message_template: { subject: 'Review', body: 'Body' },
        debug_mode: { enabled: false, channels: [] },
        form_content: '',
        inputs: [
          {
            type: InputVarType.paragraph,
            output_variable_name: 'review_note',
            default: { type: 'constant', selector: [], value: '' },
          },
        ],
        user_actions: [],
        timeout: 36,
        timeout_unit: 'hour',
      })

      const availableVars = toNodeAvailableVars({
        beforeNodes: [node],
        isChatflow: false,
        filterVar: () => true,
        allPluginInfoList: {},
      })

      expect(availableVars.find((item) => item.nodeId === 'node-1')?.vars).toEqual([
        { variable: 'review_note', type: VarType.string },
        { variable: '__action_id', type: VarType.string },
        { variable: '__action_value', type: VarType.string },
        { variable: '__rendered_content', type: VarType.string },
      ])
    })

    it('excludes LLM environment aliases from generic variable pickers', () => {
      const environmentVariables: EnvironmentVariable[] = [
        {
          id: 'text-env',
          name: 'query',
          value: 'hello',
          value_type: 'string',
          description: '',
        },
        {
          id: 'llm-env',
          name: 'shared_model',
          value: { provider: 'provider', name: 'model', mode: 'chat' },
          value_type: 'llm',
          description: '',
        },
      ]

      const availableVars = toNodeAvailableVars({
        beforeNodes: [],
        isChatflow: false,
        environmentVariables,
        filterVar: () => true,
        allPluginInfoList: {},
      })

      expect(availableVars.find((item) => item.nodeId === 'env')?.vars).toEqual([
        expect.objectContaining({ variable: 'env.query', type: 'string' }),
      ])
    })

    it.each([null, undefined])(
      'keeps the built-in legacy Agent outputs without an output schema: %s',
      (output_schema) => {
        const node = createNode<AgentNodeType>({
          type: BlockEnum.Agent,
          title: 'Agent',
          desc: '',
          output_schema,
        })
        const availableVars = toNodeAvailableVars({
          beforeNodes: [node],
          isChatflow: false,
          filterVar: () => true,
          allPluginInfoList: {},
        })
        expect(availableVars.find((item) => item.nodeId === node.id)?.vars).toEqual(
          expect.arrayContaining([
            expect.objectContaining({ variable: 'text', type: VarType.string }),
            expect.objectContaining({ variable: 'json', type: VarType.arrayObject }),
          ]),
        )
      },
    )

    it('keeps legacy Agent JSON Schema outputs selectable with canonical variable types', () => {
      const node = createNode<AgentNodeType>({
        type: BlockEnum.Agent,
        title: 'Agent',
        desc: '',
        output_schema: {
          properties: {
            answer: { type: 'string' },
            scores: { type: 'array', items: { type: 'number' } },
            allowed: true,
            forbidden: false,
            unspecified: {},
            emptyType: { type: '' },
          },
        },
      })
      const options = { beforeNodes: [node], isChatflow: false, allPluginInfoList: {} }
      const availableVars = toNodeAvailableVars({ ...options, filterVar: () => true })
      expect(availableVars.find((item) => item.nodeId === node.id)?.vars).toEqual(
        expect.arrayContaining([
          { variable: 'answer', type: VarType.string },
          { variable: 'scores', type: VarType.arrayNumber },
          { variable: 'allowed', type: VarType.any },
          { variable: 'forbidden', type: VarType.any },
          { variable: 'unspecified', type: VarType.any },
          { variable: 'emptyType', type: VarType.any },
        ]),
      )
      const stringVars = toNodeAvailableVars({
        ...options,
        filterVar: (variable) => variable.type === VarType.string,
      })
      expect(stringVars.find((item) => item.nodeId === node.id)?.vars).toContainEqual({
        variable: 'answer',
        type: VarType.string,
      })
      expect(stringVars.find((item) => item.nodeId === node.id)?.vars).not.toContainEqual(
        expect.objectContaining({ variable: 'scores' }),
      )
    })

    it('uses Agent v2 default declared outputs for agent nodes', () => {
      const node = createNode<AgentV2NodeType>({
        type: BlockEnum.Agent,
        title: 'Agent',
        desc: '',
        agent_node_kind: 'dify_agent',
        version: '2',
      })

      const availableVars = toNodeAvailableVars({
        beforeNodes: [node],
        isChatflow: false,
        filterVar: () => true,
        allPluginInfoList: {},
      })

      expect(availableVars).toEqual(
        expect.arrayContaining([
          expect.objectContaining({
            nodeId: 'node-1',
            vars: [{ variable: 'text', type: VarType.string }],
          }),
        ]),
      )
    })

    it('uses Agent v2 declared outputs from graph data', () => {
      const node = createNode<AgentV2NodeType>({
        type: BlockEnum.AgentV2,
        title: 'Agent',
        desc: '',
        agent_node_kind: 'dify_agent',
        agent_declared_outputs: [
          {
            name: 'summary',
            type: 'string',
            description: 'Short summary',
          },
          {
            name: 'attachments',
            type: 'array',
            array_item: {
              type: 'file',
            },
          },
        ],
        version: '2',
      })

      const availableVars = toNodeAvailableVars({
        beforeNodes: [node],
        isChatflow: false,
        filterVar: () => true,
        allPluginInfoList: {},
      })

      expect(availableVars).toEqual(
        expect.arrayContaining([
          expect.objectContaining({
            nodeId: 'node-1',
            vars: [
              { variable: 'text', type: VarType.string },
              { variable: 'summary', type: VarType.string },
              { variable: 'attachments', type: VarType.arrayFile },
            ],
          }),
        ]),
      )
    })

    it('exposes nested Agent v2 object fields to downstream pickers', () => {
      const node = createNode<AgentV2NodeType>({
        type: BlockEnum.AgentV2,
        title: 'Agent',
        desc: '',
        agent_node_kind: 'dify_agent',
        version: '2',
        agent_declared_outputs: [
          {
            name: 'report',
            type: 'object',
            children: [
              {
                name: 'metrics',
                type: 'object',
                required: true,
                children: [{ name: 'score', type: 'number', required: true }],
              },
            ],
          },
        ],
      })

      const availableVars = toNodeAvailableVars({
        beforeNodes: [node],
        isChatflow: false,
        filterVar: () => true,
        allPluginInfoList: {},
      })

      expect(availableVars.find((item) => item.nodeId === node.id)?.vars).toEqual(
        expect.arrayContaining([
          {
            variable: 'report',
            type: VarType.object,
            children: [
              {
                variable: 'metrics',
                type: VarType.object,
                children: [{ variable: 'score', type: VarType.number }],
              },
            ],
          },
        ]),
      )
    })

    it('keeps nested Agent v2 number fields in a number-only picker', () => {
      const node = createNode<AgentV2NodeType>({
        type: BlockEnum.AgentV2,
        title: 'Agent',
        desc: '',
        agent_node_kind: 'dify_agent',
        version: '2',
        agent_declared_outputs: [
          {
            name: 'report',
            type: 'object',
            children: [
              {
                name: 'metrics',
                type: 'object',
                required: true,
                children: [
                  { name: 'score', type: 'number', required: true },
                  { name: 'label', type: 'string', required: false },
                ],
              },
              { name: 'title', type: 'string', required: false },
            ],
          },
          { name: 'summary', type: 'string' },
        ],
      })

      const availableVars = toNodeAvailableVars({
        beforeNodes: [node],
        isChatflow: false,
        filterVar: (variable) => variable.type === VarType.number,
        allPluginInfoList: {},
      })

      expect(availableVars.find((item) => item.nodeId === node.id)?.vars).toEqual([
        {
          variable: 'report',
          type: VarType.object,
          children: [
            {
              variable: 'metrics',
              type: VarType.object,
              children: [{ variable: 'score', type: VarType.number }],
            },
          ],
        },
      ])
    })

    it('exposes the default text selector when an external agent has an empty declaration', () => {
      const node = createNode<ExternalAgentWorkflowPreviewNodeData>({
        type: BlockEnum.AgentV2,
        title: 'External Agent',
        desc: '',
        ...createExternalAgentWorkflowPreviewData(createExternalAgentAsset()),
        agent_declared_outputs: [],
      })
      const available = toNodeAvailableVars({
        beforeNodes: [node],
        isChatflow: false,
        filterVar: () => true,
        allPluginInfoList: {},
      })
      expect(available.find((item) => item.nodeId === node.id)?.vars).toContainEqual({
        variable: 'text',
        type: VarType.string,
      })
    })

    it.each([BlockEnum.Agent, BlockEnum.AgentV2])(
      'uses external agent declared outputs without Dify system output: %s',
      (type) => {
        const node = createNode<ExternalAgentWorkflowPreviewNodeData>({
          type,
          title: 'External Agent',
          desc: '',
          ...createExternalAgentWorkflowPreviewData(createExternalAgentAsset()),
          agent_declared_outputs: [
            {
              name: 'attachments',
              type: 'array',
              array_item: { type: 'file' },
              required: false,
            },
          ],
        })

        const availableVars = toNodeAvailableVars({
          beforeNodes: [node],
          isChatflow: false,
          filterVar: () => true,
          allPluginInfoList: {},
        })

        const externalAgentVars = availableVars.find((item) => item.nodeId === 'node-1')?.vars
        expect(externalAgentVars).toContainEqual({
          variable: 'attachments',
          type: VarType.arrayFile,
        })
        expect(externalAgentVars).not.toContainEqual(expect.objectContaining({ variable: 'text' }))
      },
    )
  })

  describe('getNodeUsedVars', () => {
    const createListNode = (enabled: boolean) =>
      createNode<ListFilterNodeType>({
        type: BlockEnum.ListFilter,
        title: 'List',
        desc: '',
        variable: ['source', 'items'],
        var_type: VarType.arrayNumber,
        item_var_type: VarType.number,
        filter_by: {
          enabled,
          conditions: [{ key: '', comparison_operator: '≥', value: '{{#source.minimum#}}' }],
        },
        extract_by: { enabled, serial: '{{#source.serial#}}' },
        order_by: { enabled: false, key: '', value: 'asc' },
        limit: { enabled: false },
      })

    it('maps every active list dependency to its container debug input key', () => {
      const node = createListNode(true)
      const selectors = getNodeUsedVars(node, { forExecution: true })

      expect(selectors).toEqual([
        ['source', 'items'],
        ['source', 'minimum'],
        ['source', 'serial'],
      ])
      expect(selectors.map((selector) => getNodeUsedVarPassToServerKey(node, selector))).toEqual([
        '#source.items#',
        '#source.minimum#',
        '#source.serial#',
      ])
    })

    it('excludes disabled list settings from execution while retaining saved references', () => {
      const node = createListNode(false)

      expect(getNodeUsedVars(node, { forExecution: true })).toEqual([['source', 'items']])
      expect(getNodeUsedVars(node)).toEqual([
        ['source', 'items'],
        ['source', 'minimum'],
        ['source', 'serial'],
      ])
    })

    it.each(['empty', 'not empty'] as const)(
      'ignores hidden operands for %s during execution and keeps them for renaming',
      (comparisonOperator) => {
        const node = createListNode(true)
        node.data.extract_by.enabled = false
        node.data.filter_by.conditions = [
          { key: '', comparison_operator: comparisonOperator, value: '{{#deleted.old#}}' },
        ]

        expect(getNodeUsedVars(node, { forExecution: true })).toEqual([['source', 'items']])
        expect(getNodeUsedVars(node)).toContainEqual(['deleted', 'old'])
        const renamed = updateNodeVars(node, ['deleted', 'old'], ['restored', 'value'])
        expect(getNodeUsedVars(renamed)).toContainEqual(['restored', 'value'])
      },
    )

    it('renames saved list filter and extraction references', () => {
      const node = createListNode(false)

      const renamedFilter = updateNodeVars(node, ['source', 'minimum'], ['renamed', 'minimum'])
      const renamed = updateNodeVars(renamedFilter, ['source', 'serial'], ['renamed', 'serial'])

      expect(getNodeUsedVars(renamed)).toEqual([
        ['source', 'items'],
        ['renamed', 'minimum'],
        ['renamed', 'serial'],
      ])
    })

    it('should read variables from llm jinja prompt text', () => {
      const node = createNode<LLMNodeType>(
        createLLMNodeData([
          createPromptItem({
            edition_type: EditionType.jinja2,
            jinja2_text: 'Hello {{#env.API_KEY#}}',
          }),
        ]),
      )

      expect(getNodeUsedVars(node)).toContainEqual(['env', 'API_KEY'])
    })

    it('should read an LLM model environment selector', () => {
      const node = createNode<LLMNodeType>({
        ...createLLMNodeData([]),
        model_selector: ['env', 'for_summarize'],
      })

      expect(getNodeUsedVars(node)).toContainEqual(['env', 'for_summarize'])
    })

    it('should read variables from human input email body', () => {
      const node = createNode<HumanInputNodeType>({
        type: BlockEnum.HumanInput,
        title: 'Human Input',
        desc: '',
        form_content: '',
        inputs: [
          {
            type: InputVarType.paragraph,
            output_variable_name: 'summary',
            default: {
              type: 'variable',
              selector: ['conversation', 'memory'],
              value: '',
            },
          },
          {
            type: InputVarType.select,
            output_variable_name: 'decision',
            option_source: {
              type: 'variable',
              selector: ['env', 'OPTIONS'],
              value: [],
            },
          },
        ],
        user_actions: [],
        timeout: 1,
        timeout_unit: 'day',
        delivery_methods: [
          {
            id: 'email',
            type: DeliveryMethodType.Email,
            enabled: true,
            config: {
              recipients: { whole_workspace: true, items: [] },
              subject: 'Subject {{#conversation.memory#}}',
              body: 'Body {{#env.API_KEY#}}',
              debug_mode: false,
            },
          },
        ],
      })

      expect(getNodeUsedVars(node)).toEqual(
        expect.arrayContaining([
          ['env', 'API_KEY'],
          ['conversation', 'memory'],
          ['env', 'OPTIONS'],
        ]),
      )
    })

    it('reads Human Input v2 recipient, template, form and input dependencies', () => {
      const node = createNode<HumanInputV2NodeType>({
        type: BlockEnum.HumanInput,
        version: '2',
        title: 'Human Input v2',
        desc: '',
        recipients_spec: [
          { type: 'dynamic_email', selector: ['start', 'recipient_email'] },
          { type: 'initiator' },
        ],
        message_template: {
          subject: 'Review {{#conversation.topic#}}',
          body: 'Body {{#env.TEMPLATE#}}',
        },
        debug_mode: { enabled: false, channels: [] },
        form_content: 'Form {{#start.request#}}',
        inputs: [
          {
            type: InputVarType.paragraph,
            output_variable_name: 'comment',
            default: { type: 'variable', selector: ['env', 'DEFAULT_COMMENT'], value: '' },
          },
        ],
        user_actions: [],
        timeout: 36,
        timeout_unit: 'hour',
      })

      expect(getNodeUsedVars(node)).toEqual(
        expect.arrayContaining([
          ['start', 'recipient_email'],
          ['conversation', 'topic'],
          ['env', 'TEMPLATE'],
          ['start', 'request'],
          ['env', 'DEFAULT_COMMENT'],
        ]),
      )
    })

    it('should read variables from agent task', () => {
      const node = createNode<AgentV2NodeType>({
        type: BlockEnum.Agent,
        title: 'Agent',
        desc: '',
        agent_node_kind: 'dify_agent',
        agent_task: 'Clarify {{#start.tender#}}',
        version: '2',
      })

      expect(getNodeUsedVars(node)).toContainEqual(['start', 'tender'])
    })

    it('reads variables from an external agent task', () => {
      const node = createNode<ExternalAgentWorkflowPreviewNodeData>({
        type: BlockEnum.Agent,
        title: 'External Agent',
        desc: '',
        ...createExternalAgentWorkflowPreviewData(createExternalAgentAsset()),
        agent_task: 'Review {{#start.contract#}}',
      })

      expect(getNodeUsedVars(node)).toContainEqual(['start', 'contract'])
    })

    it('reads both text and image selectors from a KnowledgeFS retrieval node', () => {
      const node = createNode<KnowledgeRetrievalV2NodeType>({
        type: BlockEnum.KnowledgeRetrievalV2,
        title: 'Knowledge Retrieval v2',
        desc: '',
        control_space_ids: ['space-1'],
        query_variable_selector: ['start', 'query'],
        query_attachment_selector: ['start', 'images'],
        top_n: 10,
      })

      expect(getNodeUsedVars(node)).toEqual([
        ['start', 'query'],
        ['start', 'images'],
      ])
    })

    it('reads variables referenced by KnowledgeFS metadata filter values', () => {
      const node = createNode<KnowledgeRetrievalV2NodeType>({
        type: BlockEnum.KnowledgeRetrievalV2,
        title: 'Knowledge Retrieval v2',
        desc: '',
        control_space_ids: ['space-1'],
        query_variable_selector: ['start', 'query'],
        query_attachment_selector: [],
        top_n: 10,
        metadata_filtering_conditions: {
          logical_operator: LogicalOperator.and,
          conditions: [
            {
              id: 'condition-1',
              name: 'department',
              comparison_operator: ComparisonOperator.is,
              value: '{{#start.department#}}',
            },
            {
              id: 'condition-2',
              name: 'region',
              comparison_operator: ComparisonOperator.contains,
              value: 'emea-{{#start.department#}}',
            },
          ],
        },
      })

      expect(getNodeUsedVars(node)).toContainEqual(['start', 'department'])
      expect(getNodeUsedVarPassToServerKey(node, ['start', 'department'])).toBe(
        '#start.department#',
      )
      expect(getNodeUsedVarPassToServerKey(node, ['start', 'query'])).toBe('query')
    })
  })

  describe('updateNodeVars', () => {
    it('should replace answer prompt references', () => {
      const node = createNode<AnswerNodeType>({
        type: BlockEnum.Answer,
        title: 'Answer',
        desc: '',
        answer: 'Answer {{#env.API_KEY#}}',
        variables: [],
      })

      const updatedNode = updateNodeVars(node, ['env', 'API_KEY'], ['env', 'RENAMED_KEY'])

      expect((updatedNode.data as AnswerNodeType).answer).toBe('Answer {{#env.RENAMED_KEY#}}')
    })

    it('should replace llm jinja prompt references', () => {
      const node = createNode<LLMNodeType>(
        createLLMNodeData([
          createPromptItem({
            text: '{{#env.API_KEY#}}',
            edition_type: EditionType.jinja2,
            jinja2_text: 'Hello {{#env.API_KEY#}}',
          }),
        ]),
      )

      const updatedNode = updateNodeVars(node, ['env', 'API_KEY'], ['env', 'RENAMED_KEY'])

      expect(((updatedNode.data as LLMNodeType).prompt_template as PromptItem[])[0]).toMatchObject({
        text: '{{#env.RENAMED_KEY#}}',
        jinja2_text: 'Hello {{#env.RENAMED_KEY#}}',
      })
    })

    it('should replace an LLM model environment selector', () => {
      const node = createNode<LLMNodeType>({
        ...createLLMNodeData([]),
        model_selector: ['env', 'for_summarize'],
      })

      const updatedNode = updateNodeVars(node, ['env', 'for_summarize'], ['env', 'for_research'])

      expect((updatedNode.data as LLMNodeType).model_selector).toEqual(['env', 'for_research'])
    })

    it('should replace agent task references', () => {
      const node = createNode<AgentV2NodeType>({
        type: BlockEnum.Agent,
        title: 'Agent',
        desc: '',
        agent_node_kind: 'dify_agent',
        agent_task: 'Clarify {{#start.tender#}}',
        version: '2',
      })

      const updatedNode = updateNodeVars(node, ['start', 'tender'], ['start', 'question'])

      expect((updatedNode.data as AgentV2NodeType).agent_task).toBe('Clarify {{#start.question#}}')
    })

    it('replaces variables in an external agent task', () => {
      const node = createNode<ExternalAgentWorkflowPreviewNodeData>({
        type: BlockEnum.Agent,
        title: 'External Agent',
        desc: '',
        ...createExternalAgentWorkflowPreviewData(createExternalAgentAsset()),
        agent_task: 'Review {{#start.contract#}}',
      })

      const updatedNode = updateNodeVars(node, ['start', 'contract'], ['start', 'agreement'])

      expect(updatedNode.data).toMatchObject({ agent_task: 'Review {{#start.agreement#}}' })
    })

    it('renames the KnowledgeFS retrieval image selector independently', () => {
      const node = createNode<KnowledgeRetrievalV2NodeType>({
        type: BlockEnum.KnowledgeRetrievalV2,
        title: 'Knowledge Retrieval v2',
        desc: '',
        control_space_ids: ['space-1'],
        query_variable_selector: ['start', 'query'],
        query_attachment_selector: ['start', 'images'],
        top_n: 10,
      })

      const updatedNode = updateNodeVars(node, ['start', 'images'], ['start', 'screenshots'])

      expect(updatedNode.data as KnowledgeRetrievalV2NodeType).toMatchObject({
        query_variable_selector: ['start', 'query'],
        query_attachment_selector: ['start', 'screenshots'],
      })
    })

    it('renames KnowledgeFS metadata filter variable references', () => {
      const node = createNode<KnowledgeRetrievalV2NodeType>({
        type: BlockEnum.KnowledgeRetrievalV2,
        title: 'Knowledge Retrieval v2',
        desc: '',
        control_space_ids: ['space-1'],
        query_variable_selector: ['start', 'query'],
        query_attachment_selector: [],
        top_n: 10,
        metadata_filtering_conditions: {
          logical_operator: LogicalOperator.and,
          conditions: [
            {
              id: 'condition-1',
              name: 'department',
              comparison_operator: ComparisonOperator.is,
              value: '{{#start.department#}}',
            },
            {
              id: 'condition-2',
              name: 'region',
              comparison_operator: ComparisonOperator.contains,
              value: 'emea-{{#start.department#}}',
            },
          ],
        },
      })

      const updatedNode = updateNodeVars(node, ['start', 'department'], ['start', 'team'])

      expect(
        (updatedNode.data as KnowledgeRetrievalV2NodeType).metadata_filtering_conditions
          ?.conditions,
      ).toEqual([
        expect.objectContaining({ value: '{{#start.team#}}' }),
        expect.objectContaining({ value: 'emea-{{#start.team#}}' }),
      ])
    })

    it('drops KnowledgeFS metadata filter references to a removed variable', () => {
      const node = createNode<KnowledgeRetrievalV2NodeType>({
        type: BlockEnum.KnowledgeRetrievalV2,
        title: 'Knowledge Retrieval v2',
        desc: '',
        control_space_ids: ['space-1'],
        query_variable_selector: ['start', 'query'],
        query_attachment_selector: [],
        top_n: 10,
        metadata_filtering_conditions: {
          logical_operator: LogicalOperator.and,
          conditions: [
            {
              id: 'condition-1',
              name: 'department',
              comparison_operator: ComparisonOperator.is,
              value: '{{#start.department#}}',
            },
            {
              id: 'condition-2',
              name: 'region',
              comparison_operator: ComparisonOperator.contains,
              value: 'emea-{{#start.department#}}',
            },
          ],
        },
      })

      const updatedNode = updateNodeVars(node, ['start', 'department'], [])

      expect(
        (updatedNode.data as KnowledgeRetrievalV2NodeType).metadata_filtering_conditions
          ?.conditions,
      ).toEqual([
        expect.objectContaining({ value: undefined }),
        expect.objectContaining({ value: 'emea-' }),
      ])
    })

    it('should replace human input email template references', () => {
      const node = createNode<HumanInputNodeType>({
        type: BlockEnum.HumanInput,
        title: 'Human Input',
        desc: '',
        form_content: '',
        inputs: [
          {
            type: InputVarType.paragraph,
            output_variable_name: 'summary',
            default: {
              type: 'variable',
              selector: ['env', 'API_KEY'],
              value: '',
            },
          },
          {
            type: InputVarType.select,
            output_variable_name: 'decision',
            option_source: {
              type: 'variable',
              selector: ['env', 'API_KEY'],
              value: [],
            },
          },
        ],
        user_actions: [],
        timeout: 1,
        timeout_unit: 'day',
        delivery_methods: [
          {
            id: 'email',
            type: DeliveryMethodType.Email,
            enabled: true,
            config: {
              recipients: { whole_workspace: true, items: [] },
              subject: 'Subject {{#conversation.memory#}}',
              body: 'Body {{#env.API_KEY#}}',
              debug_mode: false,
            },
          },
        ],
      })

      const updatedNode = updateNodeVars(node, ['env', 'API_KEY'], ['env', 'RENAMED_KEY'])

      expect((updatedNode.data as HumanInputNodeType).delivery_methods[0]?.config).toMatchObject({
        subject: 'Subject {{#conversation.memory#}}',
        body: 'Body {{#env.RENAMED_KEY#}}',
      })
      expect((updatedNode.data as HumanInputNodeType).inputs[0]).toMatchObject({
        default: {
          selector: ['env', 'RENAMED_KEY'],
        },
      })
      expect((updatedNode.data as HumanInputNodeType).inputs[1]).toMatchObject({
        option_source: {
          selector: ['env', 'RENAMED_KEY'],
        },
      })
    })

    it('renames Human Input v2 references without adding v1 delivery methods', () => {
      const node = createNode<HumanInputV2NodeType>({
        type: BlockEnum.HumanInput,
        version: '2',
        title: 'Human Input v2',
        desc: '',
        recipients_spec: [{ type: 'dynamic_email', selector: ['start', 'email'] }],
        message_template: {
          subject: 'Subject {{#start.email#}}',
          body: 'Body {{#start.email#}}',
        },
        debug_mode: { enabled: true, channels: ['email'] },
        form_content: 'Form {{#start.email#}}',
        inputs: [],
        user_actions: [],
        timeout: 36,
        timeout_unit: 'hour',
      })

      const updatedNode = updateNodeVars(node, ['start', 'email'], ['start', 'owner_email'])
      const data = updatedNode.data as HumanInputV2NodeType

      expect(data.recipients_spec).toEqual([
        { type: 'dynamic_email', selector: ['start', 'owner_email'] },
      ])
      expect(data.message_template).toEqual({
        subject: 'Subject {{#start.owner_email#}}',
        body: 'Body {{#start.owner_email#}}',
      })
      expect(data.form_content).toBe('Form {{#start.owner_email#}}')
      expect(data).not.toHaveProperty('delivery_methods')
    })
  })
})

it.each([
  { enabled: false, count: 2 },
  { enabled: true, count: 2 },
])(
  'maintains saved route references separately from execution inputs: %j',
  ({ enabled, count }) => {
    const node = createNode<AgentV2NodeType>({
      type: BlockEnum.AgentV2,
      title: 'Agent',
      desc: '',
      version: '2',
      agent_node_kind: 'dify_agent',
      agent_output_routes: {
        enabled,
        routes: Array.from({ length: count }, (_, index) => ({
          id: `route-${index}`,
          name: '{{#upstream.foo#}}',
        })),
      },
    })
    const users = findUsedVarNodes(['upstream', 'foo'], [node])
    expect(users).toEqual([node])
    expect(getNodeUsedVars(node, { forExecution: true })).toEqual(
      enabled ? [['upstream', 'foo']] : [],
    )
    const renamed = updateNodeVars(
      users[0]!,
      ['upstream', 'foo'],
      ['upstream', 'bar'],
    ) as Node<AgentV2NodeType>
    expect(renamed.data.agent_output_routes?.routes?.map((route) => route.name)).toEqual(
      Array.from({ length: count }, () => '{{#upstream.bar#}}'),
    )
    const copied = updateNodeVars(
      renamed,
      ['upstream', 'bar'],
      ['copy', 'bar'],
    ) as Node<AgentV2NodeType>
    expect(getNodeUsedVars(copied)).toContainEqual(['copy', 'bar'])
    // Text references remain visible after deletion, as in Question Classifier conditions.
    const deleted = updateNodeVars(copied, ['copy', 'bar'], [])
    expect(findUsedVarNodes(['copy', 'bar'], [deleted])).toEqual([deleted])
  },
)

it('keeps datasource output variables typed through the public picker projection', () => {
  const provider = createDatasourceProvider()
  provider.declaration.datasources![0]!.output_schema = {
    properties: {
      title: { type: 'string' },
      count: { type: 'integer' },
      names: { type: 'array', items: { type: 'string' } },
      metadata: {
        type: 'object',
        properties: { summary: { type: 'string' }, enabled: { type: 'boolean' } },
      },
      unrestricted: true,
      forbidden: false,
      unknown: null,
    },
  }
  const node = createNode<DataSourceNodeType>({
    type: BlockEnum.DataSource,
    title: 'Datasource',
    desc: '',
    plugin_id: provider.plugin_id,
    provider_name: provider.provider,
    provider_type: 'local_file',
    datasource_name: 'local-file',
    datasource_label: 'Local file',
    datasource_parameters: {},
    datasource_configurations: {},
  })
  const options = {
    beforeNodes: [node],
    isChatflow: false,
    allPluginInfoList: { dataSourceList: [provider] },
  }
  const all = toNodeAvailableVars({ ...options, filterVar: () => true }).find(
    (item) => item.nodeId === node.id,
  )?.vars
  expect(all).toEqual(
    expect.arrayContaining([
      expect.objectContaining({ variable: 'file', type: VarType.file }),
      expect.objectContaining({ variable: 'title', type: VarType.string }),
      expect.objectContaining({ variable: 'count', type: VarType.integer }),
      expect.objectContaining({ variable: 'names', type: VarType.arrayString }),
      expect.objectContaining({ variable: 'unrestricted', type: VarType.any }),
      expect.objectContaining({ variable: 'forbidden', type: VarType.any }),
      expect.objectContaining({ variable: 'unknown', type: VarType.any }),
    ]),
  )
  const strings = toNodeAvailableVars({
    ...options,
    filterVar: (variable) => variable.type === VarType.string,
  }).find((item) => item.nodeId === node.id)?.vars
  expect(strings?.find((variable) => variable.variable === 'metadata')?.children).toEqual([
    expect.objectContaining({ variable: 'summary', type: VarType.string }),
  ])
  expect(strings?.find((variable) => variable.variable === 'unrestricted')).toBeUndefined()
})

describe('structFieldToVarType', () => {
  it('maps primitive, object, file, and array structured fields to VarType', () => {
    expect(structFieldToVarType({ type: Type.string })).toBe(VarType.string)
    expect(structFieldToVarType({ type: Type.number })).toBe(VarType.number)
    expect(structFieldToVarType({ type: 'integer' as Type })).toBe(VarType.integer)
    expect(structFieldToVarType({ type: Type.boolean })).toBe(VarType.boolean)
    expect(structFieldToVarType({ type: Type.object })).toBe(VarType.object)
    expect(structFieldToVarType({ type: Type.object, schemaType: 'file' })).toBe(VarType.file)
    expect(structFieldToVarType({ type: Type.array, items: { type: Type.string } })).toBe(
      VarType.arrayString,
    )
    expect(structFieldToVarType({ type: Type.array, items: { type: Type.number } })).toBe(
      VarType.arrayNumber,
    )
    expect(
      structFieldToVarType({
        type: Type.array,
        items: { type: 'integer' as unknown as typeof Type.number },
      }),
    ).toBe(VarType.arrayNumber)
    expect(structFieldToVarType({ type: Type.array, items: { type: Type.boolean } })).toBe(
      VarType.arrayBoolean,
    )
    expect(structFieldToVarType({ type: Type.array, items: { type: Type.object } })).toBe(
      VarType.arrayObject,
    )
    expect(
      structFieldToVarType({
        type: Type.array,
        items: { type: Type.object, schemaType: 'file' },
      }),
    ).toBe(VarType.arrayFile)
    expect(structFieldToVarType({ type: Type.array })).toBe(VarType.array)
    expect(structFieldToVarType({ type: ['string', 'null'] as unknown as Type })).toBe(
      VarType.string,
    )
  })
})

describe('getVarType for Agent v2 nested object fields', () => {
  it('resolves report.metrics.score as a number', () => {
    const node = createNode<AgentV2NodeType>({
      type: BlockEnum.AgentV2,
      title: 'Agent',
      desc: '',
      agent_node_kind: 'dify_agent',
      version: '2',
      agent_declared_outputs: [
        {
          name: 'report',
          type: 'object',
          children: [
            {
              name: 'metrics',
              type: 'object',
              required: true,
              children: [{ name: 'score', type: 'number', required: true }],
            },
          ],
        },
      ],
    })

    expect(
      getVarType({
        availableNodes: [node],
        isChatflow: false,
        allPluginInfoList: {},
        valueSelector: ['node-1', 'report', 'metrics', 'score'],
      }),
    ).toBe(VarType.number)
  })
})

describe('getVarType for LLM structured_output child fields', () => {
  const createBaseArgs = () => {
    const llmNode = createNode<LLMNodeType>({
      ...createLLMNodeData([]),
      structured_output_enabled: true,
      structured_output: {
        schema: {
          type: Type.object,
          properties: {
            answer: { type: Type.string },
            tags: { type: Type.array, items: { type: Type.string } },
            scores: { type: Type.array, items: { type: Type.number } },
            meta: {
              type: Type.object,
              properties: {
                confidence: { type: Type.number },
                flags: { type: Type.array, items: { type: Type.boolean } },
              },
              additionalProperties: false,
            },
          },
          additionalProperties: false,
        },
      },
    })

    return {
      availableNodes: [llmNode],
      isChatflow: false,
      allPluginInfoList: {},
    }
  }

  it('resolves primitive, array, and nested structured_output child field types', () => {
    const baseArgs = createBaseArgs()
    expect(getVarType({ ...baseArgs, valueSelector: ['node-1', 'structured_output'] })).toBe(
      VarType.object,
    )
    expect(
      getVarType({ ...baseArgs, valueSelector: ['node-1', 'structured_output', 'answer'] }),
    ).toBe(VarType.string)
    expect(
      getVarType({ ...baseArgs, valueSelector: ['node-1', 'structured_output', 'tags'] }),
    ).toBe(VarType.arrayString)
    expect(
      getVarType({ ...baseArgs, valueSelector: ['node-1', 'structured_output', 'scores'] }),
    ).toBe(VarType.arrayNumber)
    expect(
      getVarType({
        ...baseArgs,
        valueSelector: ['node-1', 'structured_output', 'meta', 'confidence'],
      }),
    ).toBe(VarType.number)
    expect(
      getVarType({
        ...baseArgs,
        valueSelector: ['node-1', 'structured_output', 'meta', 'flags'],
      }),
    ).toBe(VarType.arrayBoolean)
  })

  it.each([
    { fieldPath: ['scores'], itemType: VarType.number },
    { fieldPath: ['meta', 'flags'], itemType: VarType.boolean },
  ])('resolves a $itemType Iteration item from $fieldPath', ({ fieldPath, itemType }) => {
    expect(
      getVarType({
        ...createBaseArgs(),
        isIterationItem: true,
        valueSelector: ['node-1', 'structured_output', ...fieldPath],
      }),
    ).toBe(itemType)
  })
})
