import type { DeclaredOutputConfig } from '@dify/contracts/api/console/apps/types.gen'
import type { AgentV2NodeType } from '../types'
import { BlockEnum, VarType } from '@/app/components/workflow/types'
import { declaredOutputsToVars, getAgentV2OutputVars } from '../output-variables'

const createAgentData = (
  outputs: DeclaredOutputConfig[],
  overrides: Partial<AgentV2NodeType> = {},
): AgentV2NodeType => ({
  type: BlockEnum.AgentV2,
  title: 'Agent',
  desc: '',
  agent_node_kind: 'dify_agent',
  version: '2',
  agent_declared_outputs: outputs,
  ...overrides,
})

describe('Agent v2 output variables', () => {
  it('projects primitive, array, and mixed declared outputs', () => {
    expect(
      getAgentV2OutputVars(
        createAgentData([
          { name: 'summary', type: 'string' },
          { name: 'score', type: 'number' },
          { name: 'ok', type: 'boolean' },
          { name: 'attachment', type: 'file' },
          { name: 'tags', type: 'array', array_item: { type: 'string' } },
          { name: 'scores', type: 'array', array_item: { type: 'number' } },
          { name: 'files', type: 'array', array_item: { type: 'file' } },
        ]),
      ),
    ).toEqual([
      { variable: 'text', type: VarType.string },
      { variable: 'summary', type: VarType.string },
      { variable: 'score', type: VarType.number },
      { variable: 'ok', type: VarType.boolean },
      { variable: 'attachment', type: VarType.file },
      { variable: 'tags', type: VarType.arrayString },
      { variable: 'scores', type: VarType.arrayNumber },
      { variable: 'files', type: VarType.arrayFile },
    ])
  })

  it('exposes a single-level declared object field', () => {
    expect(
      getAgentV2OutputVars(
        createAgentData([
          {
            name: 'profile',
            type: 'object',
            children: [{ name: 'email', type: 'string', required: true }],
          },
        ]),
      ),
    ).toEqual([
      { variable: 'text', type: VarType.string },
      {
        variable: 'profile',
        type: VarType.object,
        children: [{ variable: 'email', type: VarType.string }],
      },
    ])
  })

  it('exposes deeply nested declared object fields', () => {
    expect(
      getAgentV2OutputVars(
        createAgentData([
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
        ]),
      ),
    ).toEqual([
      { variable: 'text', type: VarType.string },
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

  it('omits children for objects with no declared fields', () => {
    expect(
      declaredOutputsToVars([
        { name: 'empty_object', type: 'object' },
        { name: 'empty_children', type: 'object', children: [] },
      ]),
    ).toEqual([
      { variable: 'empty_object', type: VarType.object },
      { variable: 'empty_children', type: VarType.object },
    ])
  })

  it('exposes array[object] item fields as children', () => {
    expect(
      declaredOutputsToVars([
        {
          name: 'rows',
          type: 'array',
          array_item: {
            type: 'object',
            children: [
              { name: 'label', type: 'string' },
              {
                name: 'metrics',
                type: 'object',
                children: [{ name: 'score', type: 'number' }],
              },
            ],
          },
        },
      ]),
    ).toEqual([
      {
        variable: 'rows',
        type: VarType.arrayObject,
        children: [
          { variable: 'label', type: VarType.string },
          {
            variable: 'metrics',
            type: VarType.object,
            children: [{ variable: 'score', type: VarType.number }],
          },
        ],
      },
    ])
  })

  it('does not attach children to non-object outputs', () => {
    expect(
      declaredOutputsToVars([
        {
          name: 'summary',
          type: 'string',
          children: [{ name: 'ignored', type: 'string' }],
        },
      ]),
    ).toEqual([{ variable: 'summary', type: VarType.string }])
  })
})
