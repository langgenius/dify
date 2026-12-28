import { describe, expect, it } from 'vite-plus/test'
import { BlockEnum } from '../../types'
import { getNeededToolCollections, getWorkflowToolCollectionNeeds } from '../tool-provider'

describe('getNeededToolCollections', () => {
  it('enables only the matching collection for each explicit provider type', () => {
    expect(getNeededToolCollections('builtin')).toEqual({
      buildIn: true,
      custom: false,
      workflow: false,
      mcp: false,
    })
    expect(getNeededToolCollections('plugin')).toEqual({
      buildIn: true,
      custom: false,
      workflow: false,
      mcp: false,
    })
    expect(getNeededToolCollections('api')).toEqual({
      buildIn: false,
      custom: true,
      workflow: false,
      mcp: false,
    })
    expect(getNeededToolCollections('workflow')).toEqual({
      buildIn: false,
      custom: false,
      workflow: true,
      mcp: false,
    })
    expect(getNeededToolCollections('mcp')).toEqual({
      buildIn: false,
      custom: false,
      workflow: false,
      mcp: true,
    })
  })

  it('enables all four collections for legacy DSLs omitting provider_type', () => {
    expect(getNeededToolCollections(undefined)).toEqual({
      buildIn: true,
      custom: true,
      workflow: true,
      mcp: true,
    })
  })
})

describe('getWorkflowToolCollectionNeeds', () => {
  it('returns all false when the graph has no Tool nodes', () => {
    expect(
      getWorkflowToolCollectionNeeds([
        { data: { type: BlockEnum.Start } },
        { data: { type: BlockEnum.End } },
      ]),
    ).toEqual({
      buildIn: false,
      custom: false,
      workflow: false,
      mcp: false,
    })
  })

  it('enables only the collections used by Tool nodes in the graph', () => {
    expect(
      getWorkflowToolCollectionNeeds([
        { data: { type: BlockEnum.Start } },
        { data: { type: BlockEnum.Tool, provider_type: 'api' } },
        { data: { type: BlockEnum.Tool, provider_type: 'mcp' } },
      ]),
    ).toEqual({
      buildIn: false,
      custom: true,
      workflow: false,
      mcp: true,
    })
  })

  it('enables all four collections when a legacy Tool node omits provider_type', () => {
    expect(getWorkflowToolCollectionNeeds([{ data: { type: BlockEnum.Tool } }])).toEqual({
      buildIn: true,
      custom: true,
      workflow: true,
      mcp: true,
    })
  })

  it('enables all four collections when includeAll is true', () => {
    expect(getWorkflowToolCollectionNeeds([], true)).toEqual({
      buildIn: true,
      custom: true,
      workflow: true,
      mcp: true,
    })
  })
})
