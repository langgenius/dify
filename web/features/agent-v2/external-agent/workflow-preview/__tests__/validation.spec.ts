// @vitest-environment node

import type { ExternalAgentWorkflowPreviewNodeData } from '../types'
import { ORPCError } from '@orpc/client'
import { describe, expect, it } from 'vite-plus/test'
import { BlockEnum } from '@/app/components/workflow/types'
import { toExternalAgentOverview } from '@/features/agent-v2/external-agent/model'
import { createExternalAgentAsset, createExternalAgentDetail } from '@/test/console/external-agents'
import { createExternalAgentWorkflowPreviewData } from '../defaults'
import {
  containsExternalFileOutput,
  getExternalAgentNodeIssues,
  hasUnsupportedExternalOutputs,
} from '../validation'

describe('external workflow validation', () => {
  it('admits a bound configured external node and reports unavailable binding and asset states', () => {
    const asset = createExternalAgentAsset()
    const node: ExternalAgentWorkflowPreviewNodeData = {
      ...createExternalAgentWorkflowPreviewData(asset),
      type: BlockEnum.Agent,
      title: asset.name,
      desc: '',
      agent_binding: {
        binding_type: 'roster_agent',
        agent_id: asset.id,
        binding_epoch: 'server-epoch',
      },
      agent_task: 'Review this contract.',
    }
    const overview = toExternalAgentOverview(createExternalAgentDetail({ asset }))
    expect(getExternalAgentNodeIssues(node, overview, true, [], ['text/plain']).issues).toEqual([])
    expect(getExternalAgentNodeIssues(node, undefined, undefined, [], undefined).issues).toEqual([])
    const forbidden = new ORPCError('FORBIDDEN')
    expect(getExternalAgentNodeIssues(node, undefined, true, [], [], forbidden).issues).toEqual([
      'detailUnavailable',
    ])
    const notFound = new ORPCError('NOT_FOUND')
    const staleOverview = { ...overview, asset: { ...asset, enabled: false } }
    expect(getExternalAgentNodeIssues(node, staleOverview, true, [], [], notFound).issues).toEqual([
      'unconnected',
    ])
    expect(
      getExternalAgentNodeIssues(
        node,
        { ...overview, inputModes: ['application/pdf'] },
        true,
        [],
        ['application/pdf'],
      ).issues,
    ).toEqual(['taskInputUnsupported'])

    expect(
      getExternalAgentNodeIssues(
        { ...node, agent_binding: { binding_type: 'roster_agent' } },
        undefined,
        false,
        [],
        [],
      ).issues,
    ).toEqual(['unconnected', 'unavailable'])
    expect(
      getExternalAgentNodeIssues(
        node,
        { ...overview, asset: { ...asset, enabled: false } },
        true,
        [],
        ['text/plain'],
      ).issues,
    ).toEqual(['disabled'])
  })

  it('rejects unsupported execution retry and nested file defaults without rejecting ordinary output declarations', () => {
    expect(hasUnsupportedExternalOutputs([{ name: 'text', type: 'string', required: true }])).toBe(
      false,
    )
    expect(
      hasUnsupportedExternalOutputs([
        { name: 'text', type: 'string', failure_strategy: { retry: { enabled: true } } },
      ]),
    ).toBe(true)
    const output = {
      name: 'document',
      type: 'object' as const,
      children: [{ name: 'attachment', type: 'file' as const }],
    }
    expect(containsExternalFileOutput(output)).toBe(true)
    expect(
      hasUnsupportedExternalOutputs([
        { ...output, failure_strategy: { on_failure: 'default_value', default_value: {} } },
      ]),
    ).toBe(true)
  })

  it.each([
    { itemType: 'number', value: [], unsupported: false },
    { itemType: 'number', value: [0, 1], unsupported: false },
    { itemType: 'number', value: [0, '1'], unsupported: true },
    { itemType: 'number', value: [false], unsupported: true },
    { itemType: 'number', value: [Infinity], unsupported: true },
    { itemType: 'number', value: [null], unsupported: true },
    { itemType: 'boolean', value: [false, true], unsupported: false },
    { itemType: 'boolean', value: ['false'], unsupported: true },
    { itemType: 'string', value: [''], unsupported: false },
    { itemType: 'string', value: [1], unsupported: true },
    { itemType: 'object', value: [{}], unsupported: false },
    { itemType: 'object', value: [[]], unsupported: true },
  ] as const)(
    'marks a $itemType array default $value as unsupported=$unsupported',
    ({ itemType, value, unsupported }) => {
      expect(
        hasUnsupportedExternalOutputs([
          {
            name: 'items',
            type: 'array',
            array_item: { type: itemType },
            failure_strategy: { on_failure: 'default_value', default_value: value },
          },
        ]),
      ).toBe(unsupported)
    },
  )

  it('validates nested object members while allowing omitted optional fields and extra properties', () => {
    const array = {
      name: 'items',
      type: 'array' as const,
      array_item: {
        type: 'object' as const,
        children: [
          { name: 'score', type: 'number' as const },
          { name: 'note', type: 'string' as const, required: false },
        ],
      },
    }
    const supported = { ...array, default_value: [{ score: 0, extra: true }] }
    expect(hasUnsupportedExternalOutputs([supported])).toBe(false)
    const missingRequired = { ...array, default_value: [{}] }
    expect(hasUnsupportedExternalOutputs([missingRequired])).toBe(true)
    const wrongOptionalType = { ...array, default_value: [{ score: 0, note: false }] }
    expect(hasUnsupportedExternalOutputs([wrongOptionalType])).toBe(true)
  })
})
