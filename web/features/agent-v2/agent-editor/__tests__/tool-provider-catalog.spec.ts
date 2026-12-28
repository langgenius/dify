// @vitest-environment node

import type { ToolParameter } from '@/app/components/tools/types'
import { zToolApiEntity } from '@dify/contracts/api/console/workspaces/zod.gen'
import { describe, expect, it } from 'vite-plus/test'
import { checkToolSettings } from '@/app/components/tools/utils/agent-settings'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { agentSoulConfigToFormState } from '@/features/agent-v2/agent-composer/conversions'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import { createAgentToolProviderCatalog, getAgentToolPublishIssues } from '../tool-provider-catalog'

const label = { en_US: 'Setting', zh_Hans: '设置' }
const field = (overrides: Partial<ToolParameter> = {}): ToolParameter => ({
  name: 'model',
  label,
  human_description: label,
  llm_description: '',
  type: 'select',
  required: true,
  multiple: false,
  form: 'form',
  options: [{ value: 'active', label }],
  ...overrides,
})

const draftFor = (provider: string, operation: string) =>
  agentSoulConfigToFormState({
    tools: {
      dify_tools: [
        {
          provider_type: 'builtin',
          provider_id: provider,
          tool_name: operation,
          credential_type: 'unauthorized',
        },
      ],
    },
  })

function catalogFor(provider: string, operation: string, parameters: ToolParameter[]) {
  const entry = createToolProviderFixture({
    id: provider,
    name: provider,
    is_team_authorization: true,
    allow_delete: false,
    tools: [
      zToolApiEntity.parse({
        name: operation,
        author: 'Dify',
        label,
        description: label,
        labels: [],
        output_schema: {},
        parameters,
      }),
    ],
  })
  return createAgentToolProviderCatalog({ buildInTools: selectToolsWithProvider([entry]) })
}

describe('Agent tool readiness', () => {
  it('distinguishes loading, unavailable, removed providers and removed operations', () => {
    const draft = draftFor('db', 'old')
    const loading = createAgentToolProviderCatalog({})
    expect(getAgentToolPublishIssues(draft.tools, loading, draft)[0]?.type).toBe('loading')
    expect(
      getAgentToolPublishIssues(
        draft.tools,
        { ...loading, failedProviderTypes: new Set(['builtin']) },
        draft,
      )[0]?.type,
    ).toBe('retry')
    expect(
      getAgentToolPublishIssues(
        draft.tools,
        createAgentToolProviderCatalog({ buildInTools: [] }),
        draft,
      )[0]?.type,
    ).toBe('uninstalled')
    expect(
      getAgentToolPublishIssues(draft.tools, catalogFor('db', 'new', []), draft)[0]?.type,
    ).toBe('unavailable')
  })

  it('requires an available Agent Knowledge Base instead of a hand-authored resource', () => {
    const draft = draftFor('knowledge_fs', 'create_research_task')
    const catalog = catalogFor('knowledge_fs', 'create_research_task', [
      field({ name: 'resource', type: 'object' }),
    ])
    draft.knowledgeRetrievals = [
      { id: 'classic' },
      { id: 'lost', controlSpaceId: 'old', isMissing: true },
    ]
    expect(
      getAgentToolPublishIssues(draft.tools, catalog, draft).map((issue) => issue.type),
    ).toEqual(['knowledge'])
    draft.knowledgeRetrievals.push({ id: 'one', controlSpaceId: 'active' })
    expect(getAgentToolPublishIssues(draft.tools, catalog, draft)).toEqual([])
  })

  it('checks declared defaults separately from saved selections and only falls back when omitted', () => {
    const draft = draftFor('audio', 'asr')
    const check = (parameter: ToolParameter) =>
      getAgentToolPublishIssues(draft.tools, catalogFor('audio', 'asr', [parameter]), draft)
    expect(check(field())).toEqual([])
    expect(check(field({ options: [] }))[0]?.type).toBe('audio')
    const stale = field({ default: 'retired' })
    expect(check(stale)[0]?.type).toBe('invalidDefault')
    draft.toolSettings['audio:asr'] = { model: 'active' }
    expect(check(stale)).toEqual([])
    draft.toolSettings['audio:asr'] = { model: 'old' }
    expect(check(field())[0]?.type).toBe('invalidOption')
  })

  it('reports missing choices before blank audio selections or defaults', () => {
    const draft = draftFor('audio', 'tts')
    for (const [saved, fallback] of [
      ['', undefined],
      ['  ', undefined],
      [undefined, ''],
    ]) {
      draft.toolSettings['audio:tts'] = { model: saved }
      const catalog = catalogFor('audio', 'tts', [field({ options: [], default: fallback })])
      expect(
        getAgentToolPublishIssues(draft.tools, catalog, draft).map((issue) => issue.type),
      ).toEqual(['audio'])
    }
    expect(checkToolSettings([field({ options: [], required: false })], { model: '' })).toEqual([])
    expect(
      checkToolSettings([field({ options: [], required: false })], { model: 'old' })[0]?.type,
    ).toBe('noOptions')
  })

  it('normalizes empty legacy comma lists before checking required selections', () => {
    const multiple = field({ multiple: true })
    for (const model of [',', ' , ', ' , , ']) {
      expect(checkToolSettings([multiple], { model })[0]?.type).toBe('missing')
      expect(checkToolSettings([{ ...multiple, required: false }], { model })).toEqual([])
    }
    expect(checkToolSettings([multiple], { model: ' active, ' })).toEqual([])
  })

  it('validates visible form settings only, preserving zero, false and model arguments', () => {
    const fields = [
      field({ name: 'count', type: 'number' }),
      field({ name: 'flag', type: 'boolean' }),
      field({ name: 'query', form: 'llm' }),
      field({ name: 'text', type: 'string' }),
      field({ name: 'hidden', show_on: [{ variable: 'text', value: 'yes' }] }),
      field({ name: 'selection', type: 'model-selector' }),
      field({ name: 'app', type: 'app-selector' }),
      field({ name: 'tags', multiple: true }),
      field({ name: 'files', type: 'files' }),
      field({ name: 'key', type: 'secret-input' }),
      field({ name: 'dynamic', type: 'dynamic-select', options: [] }),
    ]
    const issues = checkToolSettings(fields, {
      count: 0,
      flag: false,
      text: ' ',
      selection: { model: 'm' },
      app: {},
      tags: [],
      dynamic: 'a',
    })
    expect(issues.map((issue) => issue.parameter)).toEqual([
      'text',
      'selection',
      'app',
      'tags',
      'files',
      'key',
      'dynamic',
    ])
    expect(issues.filter((issue) => issue.type === 'unsupported')).toHaveLength(2)
    expect(issues.at(-1)).toMatchObject({ type: 'pending', warning: true })
    expect(
      checkToolSettings([field({ multiple: true })], { model: ['active', 'retired'] })[0]?.type,
    ).toBe('invalidOption')
  })
})
