import type { QueryKey } from '@tanstack/react-query'
import type { EditorResource } from '@/app/components/workflow/editor-resource/resource'
import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { useVersionMutations } from '../use-version-mutations'

const mockRequest = vi.hoisted(() => vi.fn<typeof import('@/service/base').request>())

vi.mock('@/service/base', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/base')>()),
  request: (...args: Parameters<typeof import('@/service/base').request>) => mockRequest(...args),
}))

const cases = [
  {
    resource: {
      kind: 'app',
      collaborationEnabled: false,
      appId: 'owner',
      mode: 'workflow',
    } satisfies EditorResource,
    path: '/apps/owner/workflows/version-1',
    workflowsKey: (id: string) =>
      consoleQuery.apps.byAppId.workflows.get.key({
        input: { params: { app_id: id } },
      }),
    infiniteWorkflowsKey: (id: string) =>
      consoleQuery.apps.byAppId.workflows.get.key({
        type: 'infinite',
        input: { params: { app_id: id } },
      }),
  },
  {
    resource: { kind: 'knowledge-pipeline', pipelineId: 'owner' } satisfies EditorResource,
    path: '/rag/pipelines/owner/workflows/version-1',
    workflowsKey: (id: string) =>
      consoleQuery.rag.pipelines.byPipelineId.workflows.get.key({
        input: { params: { pipeline_id: id } },
      }),
    infiniteWorkflowsKey: (id: string) =>
      consoleQuery.rag.pipelines.byPipelineId.workflows.get.key({
        type: 'infinite',
        input: { params: { pipeline_id: id } },
      }),
  },
  {
    resource: { kind: 'snippet', snippetId: 'owner' } satisfies EditorResource,
    path: '/snippets/owner/workflows/version-1',
    workflowsKey: (id: string) =>
      consoleQuery.snippets.bySnippetId.workflows.get.key({
        input: { params: { snippet_id: id } },
      }),
    infiniteWorkflowsKey: (id: string) =>
      consoleQuery.snippets.bySnippetId.workflows.get.key({
        type: 'infinite',
        input: { params: { snippet_id: id } },
      }),
  },
]

describe('useVersionMutations', () => {
  beforeEach(() => {
    mockRequest.mockReset()
  })

  afterEach(() => {
    mockRequest.mockReset()
  })

  it.each(cases)(
    'routes $resource.kind metadata updates to its matching workflow endpoint',
    async ({ resource, path, workflowsKey }) => {
      const { wrapper, queryClient } = createConsoleQueryWrapper()
      const affected = workflowsKey('owner')
      const unrelated = workflowsKey('other')
      queryClient.setQueryData(affected, { cached: true })
      queryClient.setQueryData(unrelated, { cached: true })
      mockRequest.mockResolvedValue(Response.json({ id: 'version-1' }))

      const { result, unmount } = renderHook(() => useVersionMutations(resource), { wrapper })
      try {
        await act(() =>
          result.current.updateWorkflow({
            versionId: 'version-1',
            title: 'Release 1',
            releaseNotes: 'Notes',
          }),
        )

        const [url, , options] = mockRequest.mock.calls[0]!
        expect(new URL(url).pathname).toBe(`/console/api${path}`)
        expect(options?.request?.method).toBe('PATCH')
        expect(await options?.request?.json()).toEqual({
          marked_name: 'Release 1',
          marked_comment: 'Notes',
        })
        expect(queryClient.getQueryState(affected)?.isInvalidated).toBe(true)
        expect(queryClient.getQueryState(unrelated)?.isInvalidated).toBe(false)
      } finally {
        unmount()
        queryClient.clear()
      }
    },
  )

  it.each(cases)(
    'deletes a $resource.kind version and resets only its version lists',
    async ({ resource, path, infiniteWorkflowsKey }) => {
      const { wrapper, queryClient } = createConsoleQueryWrapper()
      const affected = infiniteWorkflowsKey('owner')
      const unrelated = infiniteWorkflowsKey('other')
      const otherResources: QueryKey[] = cases
        .filter((item) => item.resource.kind !== resource.kind)
        .map((item) => item.infiniteWorkflowsKey('owner'))
      for (const queryKey of [affected, unrelated, ...otherResources])
        queryClient.setQueryData(queryKey, { pages: [], pageParams: [] })
      mockRequest.mockResolvedValue(new Response(null, { status: 204 }))

      const { result, unmount } = renderHook(() => useVersionMutations(resource), { wrapper })
      try {
        await act(() => result.current.deleteWorkflow('version-1'))

        expect(mockRequest).toHaveBeenCalledWith(
          expect.stringContaining(path),
          expect.anything(),
          expect.objectContaining({ request: expect.objectContaining({ method: 'DELETE' }) }),
        )
        // Reset drops the cached pages so the list reloads from the first page.
        expect(queryClient.getQueryData(affected)).toBeUndefined()
        for (const queryKey of [unrelated, ...otherResources])
          expect(queryClient.getQueryData(queryKey)).toEqual({ pages: [], pageParams: [] })
      } finally {
        unmount()
        queryClient.clear()
      }
    },
  )
})
