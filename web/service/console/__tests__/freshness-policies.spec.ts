// @vitest-environment node

import { describe, expect, it } from 'vite-plus/test'
import { consoleQuery } from '@/service/console'
import { mergePolicies } from '../policies/merge'

describe('mergePolicies', () => {
  it('merges options of one procedure set by different trees', () => {
    const onSuccess = () => undefined
    expect(
      mergePolicies<Record<string, unknown>>(
        {
          a: { get: { queryOptions: { retry: false } } },
          b: { post: { mutationOptions: { onSuccess } } },
        },
        { a: { get: { queryOptions: { staleTime: 0 } } } },
      ),
    ).toEqual({
      a: { get: { queryOptions: { retry: false, staleTime: 0 } } },
      b: { post: { mutationOptions: { onSuccess } } },
    })
  })

  it('throws when two trees set the same option', () => {
    expect(() =>
      mergePolicies<Record<string, unknown>>(
        { a: { get: { queryOptions: { staleTime: 0 } } } },
        { a: { get: { queryOptions: { staleTime: 1 } } } },
      ),
    ).toThrow('a.get.queryOptions.staleTime')
  })
})

describe('freshness policies', () => {
  it('rechecks log access on reopen without reloading pages on window focus', () => {
    const options = consoleQuery.agent.byAgentId.logs.byConversationId.messages.get.infiniteOptions(
      {
        input: (page: number) => ({
          params: { agent_id: 'agent', conversation_id: 'conversation' },
          query: { page },
        }),
        initialPageParam: 1,
        getNextPageParam: () => undefined,
      },
    )
    expect(options).toMatchObject({ refetchOnWindowFocus: false, gcTime: 0, staleTime: 0 })
  })

  it('revalidates a saved token whenever its form opens', () => {
    const options = consoleQuery.account.personalAccessTokens.byTokenId.get.queryOptions({
      input: { params: { token_id: 'token-1' } },
    })
    expect(options).toMatchObject({ staleTime: 0 })
  })

  it('drops credential forms from the cache once they close', () => {
    const options =
      consoleQuery.workspaces.current.modelProviders.byProvider.credentials.get.queryOptions({
        input: { params: { provider: 'openai' }, query: {} },
      })
    expect(options).toMatchObject({ staleTime: 0, gcTime: 0 })
  })

  it('revalidates document segments whenever the chunk list mounts', () => {
    const options =
      consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.get.queryOptions({
        input: {
          params: { dataset_id: 'dataset-1', document_id: 'document-1' },
          query: { page: 1, limit: 10, keyword: '', enabled: 'all' },
        },
      })
    expect(options).toMatchObject({ refetchOnMount: 'always' })
  })

  it('revalidates the model usage inventories whenever they open', () => {
    expect(
      consoleQuery.workspaces.current.modelUsages.get.queryOptions({ input: { query: {} } }),
    ).toMatchObject({ staleTime: 0 })
    expect(
      consoleQuery.workspaces.current.knowledgeModelUsages.get.queryOptions({
        input: { query: {} },
      }),
    ).toMatchObject({ staleTime: 0 })
    expect(
      consoleQuery.workspaces.current.knowledgeModelUsages.references.get.queryOptions({
        input: { query: {} },
      }),
    ).toMatchObject({ staleTime: 0 })
  })

  it('lets a call site override the shared freshness', () => {
    const options = consoleQuery.account.personalAccessTokens.byTokenId.get.queryOptions({
      input: { params: { token_id: 'token-1' } },
      staleTime: 1000,
    })
    expect(options.staleTime).toBe(1000)
  })
})
