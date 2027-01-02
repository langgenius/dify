// @vitest-environment node
import { describe, expect, it } from 'vite-plus/test'
import { consoleQuery } from '@/service/console'
import { consoleQueryKey } from '../console/operation-hooks'

describe('consoleQueryKey parity with consoleQuery', () => {
  it.each([
    {
      name: 'features.get',
      actual: consoleQueryKey('features.get'),
      expected: consoleQuery.features.get.queryKey(),
    },
    {
      name: 'apps.byAppId.get',
      actual: consoleQueryKey('apps.byAppId.get', { params: { app_id: 'app-1' } }),
      expected: consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: 'app-1' } } }),
    },
    {
      name: 'apps.byAppId.workflows.draft.systemVariables.get',
      actual: consoleQueryKey('apps.byAppId.workflows.draft.systemVariables.get', {
        params: { app_id: 'app-1' },
      }),
      expected: consoleQuery.apps.byAppId.workflows.draft.systemVariables.get.queryKey({
        input: { params: { app_id: 'app-1' } },
      }),
    },
    {
      name: 'apps.byAppId.workflows.draft.conversationVariables.get',
      actual: consoleQueryKey('apps.byAppId.workflows.draft.conversationVariables.get', {
        params: { app_id: 'app-1' },
      }),
      expected: consoleQuery.apps.byAppId.workflows.draft.conversationVariables.get.queryKey({
        input: { params: { app_id: 'app-1' } },
      }),
    },
    {
      name: 'apps.byAppId.workflow.comments.mentionUsers.get',
      actual: consoleQueryKey('apps.byAppId.workflow.comments.mentionUsers.get', {
        params: { app_id: 'app-1' },
      }),
      expected: consoleQuery.apps.byAppId.workflow.comments.mentionUsers.get.queryKey({
        input: { params: { app_id: 'app-1' } },
      }),
    },
    {
      name: 'agent.byAgentId.get',
      actual: consoleQueryKey('agent.byAgentId.get', { params: { agent_id: 'agent-1' } }),
      expected: consoleQuery.agent.byAgentId.get.queryKey({
        input: { params: { agent_id: 'agent-1' } },
      }),
    },
    {
      name: 'spec.schemaDefinitions.get',
      actual: consoleQueryKey('spec.schemaDefinitions.get'),
      expected: consoleQuery.spec.schemaDefinitions.get.queryKey(),
    },
    {
      name: 'rag.pipelines.recommendedPlugins.get',
      actual: consoleQueryKey('rag.pipelines.recommendedPlugins.get'),
      expected: consoleQuery.rag.pipelines.recommendedPlugins.get.queryKey(),
    },
    {
      name: 'workspaces.current.triggers.get',
      actual: consoleQueryKey('workspaces.current.triggers.get', {}),
      expected: consoleQuery.workspaces.current.triggers.get.queryKey({ input: {} }),
    },
    {
      name: 'workspaces.current.humanInput.v2.testChannels.get',
      actual: consoleQueryKey('workspaces.current.humanInput.v2.testChannels.get'),
      expected: consoleQuery.workspaces.current.humanInput.v2.testChannels.get.queryKey(),
    },
    {
      name: 'workspaces.current.modelProviders.summary.get',
      actual: consoleQueryKey('workspaces.current.modelProviders.summary.get'),
      expected: consoleQuery.workspaces.current.modelProviders.summary.get.queryKey(),
    },
    {
      name: 'workspaces.current.modelProviders.credits.get',
      actual: consoleQueryKey('workspaces.current.modelProviders.credits.get'),
      expected: consoleQuery.workspaces.current.modelProviders.credits.get.queryKey(),
    },
    {
      name: 'workspaces.current.models.modelTypes.byModelType.get',
      actual: consoleQueryKey('workspaces.current.models.modelTypes.byModelType.get', {
        params: { model_type: 'llm' },
      }),
      expected: consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryKey({
        input: { params: { model_type: 'llm' } },
      }),
    },
    {
      name: 'workspaces.current.defaultModel.get',
      actual: consoleQueryKey('workspaces.current.defaultModel.get', {
        query: { model_type: 'llm' },
      }),
      expected: consoleQuery.workspaces.current.defaultModel.get.queryKey({
        input: { query: { model_type: 'llm' } },
      }),
    },
    {
      name: 'workspaces.current.tools.builtin.get',
      actual: consoleQueryKey('workspaces.current.tools.builtin.get'),
      expected: consoleQuery.workspaces.current.tools.builtin.get.queryKey(),
    },
    {
      name: 'workspaces.current.tools.api.get',
      actual: consoleQueryKey('workspaces.current.tools.api.get'),
      expected: consoleQuery.workspaces.current.tools.api.get.queryKey(),
    },
    {
      name: 'workspaces.current.tools.workflow.get',
      actual: consoleQueryKey('workspaces.current.tools.workflow.get'),
      expected: consoleQuery.workspaces.current.tools.workflow.get.queryKey(),
    },
    {
      name: 'workspaces.current.tools.mcp.get',
      actual: consoleQueryKey('workspaces.current.tools.mcp.get'),
      expected: consoleQuery.workspaces.current.tools.mcp.get.queryKey(),
    },
  ])('matches $name exactly', ({ actual, expected }) => {
    expect(actual).toEqual(expected)
    expect(JSON.stringify(actual)).toBe(JSON.stringify(expected))
  })
})
