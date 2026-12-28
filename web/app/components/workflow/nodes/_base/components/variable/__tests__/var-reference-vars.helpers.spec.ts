// @vitest-environment node

import type { Var } from '@/app/components/workflow/types'
import { Type } from '@/app/components/workflow/nodes/llm/types'
import { VarType } from '@/app/components/workflow/types'
import {
  filterReferenceVars,
  getValueSelector,
  getVariableCategory,
  getVariableDisplayName,
  objectChildrenToStructuredOutput,
  resolveSelectedChildVar,
} from '../var-reference-vars.helpers'

describe('var-reference-vars helpers', () => {
  it('should derive display names for flat and mapped variables', () => {
    expect(getVariableDisplayName('sys.files', false)).toBe('files')
    expect(getVariableDisplayName('current', true, true)).toBe('current_code')
    expect(getVariableDisplayName('foo', true, false)).toBe('foo')
  })

  it('should resolve variable categories', () => {
    expect(getVariableCategory({ isEnv: true, isChatVar: false })).toBe('environment')
    expect(getVariableCategory({ isEnv: false, isChatVar: true })).toBe('conversation')
    expect(getVariableCategory({ isEnv: false, isChatVar: false, isLoopVar: true })).toBe('loop')
    expect(getVariableCategory({ isEnv: false, isChatVar: false, isRagVariable: true })).toBe('rag')
  })

  it('should build selectors by variable scope and file support', () => {
    const itemData: Var = { variable: 'output', type: VarType.string }
    expect(
      getValueSelector({
        itemData,
        isFlat: true,
        isSupportFileVar: true,
        isFile: false,
        isSys: false,
        isEnv: false,
        isChatVar: false,
        nodeId: 'node-1',
        objPath: [],
      }),
    ).toEqual(['output'])

    expect(
      getValueSelector({
        itemData: { variable: 'env.apiKey', type: VarType.string },
        isFlat: false,
        isSupportFileVar: true,
        isFile: false,
        isSys: false,
        isEnv: true,
        isChatVar: false,
        nodeId: 'node-1',
        objPath: ['parent'],
      }),
    ).toEqual(['parent', 'env', 'apiKey'])

    expect(
      getValueSelector({
        itemData: { variable: 'file', type: VarType.file },
        isFlat: false,
        isSupportFileVar: false,
        isFile: true,
        isSys: false,
        isEnv: false,
        isChatVar: false,
        nodeId: 'node-1',
        objPath: [],
      }),
    ).toBeUndefined()
  })

  it('should filter out invalid vars and apply search text', () => {
    const vars = filterReferenceVars(
      [
        {
          title: 'Node A',
          nodeId: 'node-a',
          vars: [
            { variable: 'valid_name', type: VarType.string },
            { variable: 'invalid_another-key', type: VarType.string },
          ],
        },
        {
          title: 'Node B',
          nodeId: 'node-b',
          vars: [{ variable: 'another_value', type: VarType.string }],
        },
      ],
      'another',
    )

    expect(vars).toHaveLength(1)
    expect(vars[0]!.title).toBe('Node B')
    expect(vars[0]!.vars).toEqual([expect.objectContaining({ variable: 'another_value' })])
  })

  it('rejects unsupported variable selectors after resolving their scope', () => {
    const resolve = (itemData: Var) =>
      getValueSelector({
        itemData,
        isSupportFileVar: true,
        isFile: itemData.type === VarType.file,
        isSys: false,
        isEnv: itemData.variable.startsWith('env.'),
        isChatVar: false,
        nodeId: 'source',
        objPath: [],
        filterVar: (variable, selector) =>
          variable.type === VarType.string && selector[0] === 'env',
      })

    expect(resolve({ variable: 'env.label', type: VarType.string })).toEqual(['env', 'label'])
    expect(resolve({ variable: 'env.payload', type: VarType.object })).toBeUndefined()
    expect(resolve({ variable: 'asset', type: VarType.file })).toBeUndefined()
    expect(resolve({ variable: 'label', type: VarType.string })).toBeUndefined()
  })

  it('should keep parent vars when search text matches a child variable', () => {
    const vars = filterReferenceVars(
      [
        {
          title: 'Node A',
          nodeId: 'node-a',
          vars: [
            {
              variable: 'payload',
              type: VarType.object,
              children: [{ variable: 'child_name', type: VarType.string }],
            },
          ],
        },
        {
          title: 'Node B',
          nodeId: 'node-b',
          vars: [{ variable: 'other_value', type: VarType.string }],
        },
      ],
      'child',
    )

    expect(vars).toHaveLength(1)
    expect(vars[0]!.title).toBe('Node A')
    expect(vars[0]!.vars).toEqual([expect.objectContaining({ variable: 'payload' })])
  })

  it('should resolve child Var metadata for array children and structured_output schemas', () => {
    const objWithArrayChildren: Var = {
      variable: 'group',
      type: VarType.object,
      children: [
        { variable: 'tags', type: VarType.arrayString },
        { variable: 'count', type: VarType.integer },
      ],
    }

    expect(
      resolveSelectedChildVar(objWithArrayChildren, ['node-1', 'group', 'tags'], {
        type: Type.array,
      }),
    ).toEqual({ variable: 'tags', type: VarType.arrayString })

    const structuredParent: Var = {
      variable: 'structured_output',
      type: VarType.object,
      children: {
        schema: {
          type: Type.object,
          additionalProperties: false,
          properties: {
            nested: {
              type: Type.object,
              properties: {
                items: { type: Type.array, items: { type: Type.object } },
              },
            },
          },
        },
      },
    }

    expect(
      resolveSelectedChildVar(structuredParent, ['llm-1', 'structured_output', 'nested', 'items']),
    ).toEqual({ variable: 'items', type: VarType.arrayObject })

    expect(resolveSelectedChildVar(structuredParent, ['llm-1', 'structured_output'])).toBe(
      structuredParent,
    )
  })

  it('converts nested object children into a structured picker schema', () => {
    expect(
      objectChildrenToStructuredOutput([
        {
          variable: 'metrics',
          type: VarType.object,
          children: [{ variable: 'score', type: VarType.number }],
        },
      ]),
    ).toEqual({
      schema: {
        type: Type.object,
        properties: {
          metrics: {
            type: Type.object,
            properties: {
              score: { type: Type.number },
            },
          },
        },
        required: [],
        additionalProperties: false,
      },
    })
  })
})
