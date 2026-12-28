import type { SkillReferenceResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { QueryClient } from '@tanstack/react-query'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { consoleQueryKey } from '@/test/console/operation-hooks'
import { createDeferred } from '@/test/deferred'
import {
  createAgentReference,
  createSkillDetail,
  createSkillVersion,
  getMocks,
  openVersionRowActions,
  renderSkillDetailPage,
  resetDetailPageFixture,
} from './detail-page.fixture'

const mocks = getMocks()

function getVersionRequests(action: 'restore' | 'delete') {
  return mocks.request.mock.calls
    .map(([, , options]) => options.request)
    .filter((request) => {
      const path = new URL(request.url).pathname
      return action === 'restore'
        ? request.method === 'POST' && path.endsWith('/skills/skill-1/restore')
        : request.method === 'DELETE' && path.endsWith('/skills/skill-1/versions/version-1')
    })
}

describe('SkillDetailPage publishing', () => {
  beforeEach(resetDetailPageFixture)

  it('shows only the detailed backend error when publishing fails', async () => {
    const user = userEvent.setup()
    mocks.publishSkillMutationFn.mockRejectedValueOnce(
      new Error('SKILL.md frontmatter name is required'),
    )

    renderSkillDetailPage()

    await user.click(
      await screen.findByRole('button', {
        name: 'skill.skillManagement.detail.publishUpdate',
      }),
    )

    await waitFor(() => {
      expect(mocks.toastError).toHaveBeenCalledWith('SKILL.md frontmatter name is required')
    })
    expect(mocks.toastError).toHaveBeenCalledTimes(1)
  })

  it('shows a publish confirmation for referenced skills before publishing updates', async () => {
    const user = userEvent.setup()
    mocks.skillDetail = createSkillDetail({ reference_count: 1 })
    mocks.skillReferencesQueryOptions.mockImplementation(() => ({
      queryFn: async () => ({
        data: [createAgentReference()],
      }),
    }))

    renderSkillDetailPage()

    await user.click(
      await screen.findByRole('button', {
        name: 'skill.skillManagement.detail.publishUpdate',
      }),
    )

    expect(
      await screen.findByText('skill.skillManagement.detail.publishReferencesTitle'),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Support Agent/ })).toHaveAttribute(
      'href',
      '/agents/agent-1/configure',
    )
    expect(mocks.publishSkillMutationFn).not.toHaveBeenCalled()

    const publishDialog = screen.getByRole('dialog', {
      name: 'skill.skillManagement.detail.publishReferencesTitle',
    })
    expect(screen.getByTestId('skill-publish-bar')).not.toBeVisible()
    await user.click(
      within(publishDialog).getByRole('button', {
        name: 'skill.skillManagement.detail.publishUpdate',
      }),
    )

    await waitFor(() => {
      expect(mocks.publishSkillMutationFn).toHaveBeenCalledWith(
        { params: { skill_id: 'skill-1' }, body: {} },
        expect.anything(),
      )
    })
  })

  it('prevents another publication while the request is pending and exposes the published result', async () => {
    const user = userEvent.setup()
    let resolvePublish!: (version: ReturnType<typeof createSkillVersion>) => void
    mocks.publishSkillMutationFn.mockReturnValueOnce(
      new Promise((resolve) => {
        resolvePublish = resolve
      }),
    )
    renderSkillDetailPage()
    const publish = await screen.findByRole('button', {
      name: 'skill.skillManagement.detail.publishUpdate',
    })
    await user.click(publish)
    await waitFor(() => expect(mocks.publishSkillMutationFn).toHaveBeenCalledOnce())
    await user.click(publish)
    expect(mocks.publishSkillMutationFn).toHaveBeenCalledOnce()
    expect(mocks.toastSuccess).not.toHaveBeenCalled()

    await act(async () => {
      const version = createSkillVersion({
        id: 'version-2',
        version_number: 2,
        created_at: 1784638492,
      })
      mocks.skillDetail = {
        ...mocks.skillDetail!,
        latest_published_at: version.created_at,
        latest_published_version_id: version.id,
        latest_published_version_number: version.version_number,
      }
      resolvePublish(version)
    })
    expect(
      await screen.findByRole('button', { name: 'skill.skillManagement.detail.published' }),
    ).toBeDisabled()
    expect(mocks.toastSuccess).toHaveBeenCalledWith('skill.skillManagement.detail.publishSuccess')
  })

  it('refreshes a fresh empty references cache before publishing', async () => {
    const user = userEvent.setup()
    const queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false, staleTime: Infinity },
        mutations: { retry: false },
      },
    })
    const referencesQueryKey = consoleQueryKey(
      'workspaces.current.skills.bySkillId.references.get',
      {
        params: {
          skill_id: 'skill-1',
        },
      },
    )
    let remoteReferences: SkillReferenceResponse[] = []
    const referencesQueryFn = vi.fn(async () => ({ data: remoteReferences }))
    mocks.skillDetail = createSkillDetail({ reference_count: 0 })
    mocks.skillReferencesQueryOptions.mockImplementation(() => ({
      queryFn: referencesQueryFn,
    }))
    queryClient.setQueryData(referencesQueryKey, { data: [] })

    renderSkillDetailPage({ queryClient })

    await waitFor(() => {
      expect(referencesQueryFn).toHaveBeenCalled()
      expect(queryClient.getQueryState(referencesQueryKey)?.fetchStatus).toBe('idle')
    })
    remoteReferences = [
      createAgentReference({
        display_name: 'Fresh Cache Agent',
        name: 'fresh-cache-agent',
      }),
    ]
    referencesQueryFn.mockClear()

    await user.click(
      await screen.findByRole('button', {
        name: 'skill.skillManagement.detail.publishUpdate',
      }),
    )

    expect(referencesQueryFn).toHaveBeenCalled()
    expect(
      await screen.findByRole('dialog', {
        name: 'skill.skillManagement.detail.publishReferencesTitle',
      }),
    ).toBeInTheDocument()
    expect(
      screen.getByText('skill.skillManagement.detail.publishReferencesDescription:{"count":1}'),
    ).toBeInTheDocument()
    expect(await screen.findByText('Fresh Cache Agent')).toBeInTheDocument()
    expect(mocks.publishSkillMutationFn).not.toHaveBeenCalled()
  })

  it('does not publish when refreshing references fails', async () => {
    const user = userEvent.setup()
    const queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false, staleTime: Infinity },
        mutations: { retry: false },
      },
    })
    let refreshShouldFail = false
    const referencesQueryFn = vi.fn(async () => {
      if (refreshShouldFail) throw new Error('references unavailable')
      return { data: [] }
    })
    mocks.skillDetail = createSkillDetail({ reference_count: 0 })
    mocks.skillReferencesQueryOptions.mockImplementation(() => ({
      queryFn: referencesQueryFn,
    }))

    renderSkillDetailPage({ queryClient })

    await waitFor(() => {
      expect(referencesQueryFn).toHaveBeenCalled()
      expect(queryClient.isFetching()).toBe(0)
    })
    refreshShouldFail = true
    referencesQueryFn.mockClear()

    await user.click(
      await screen.findByRole('button', {
        name: 'skill.skillManagement.detail.publishUpdate',
      }),
    )

    await waitFor(() => expect(referencesQueryFn).toHaveBeenCalledOnce())
    expect(mocks.publishSkillMutationFn).not.toHaveBeenCalled()
    expect(
      screen.queryByRole('dialog', {
        name: 'skill.skillManagement.detail.publishReferencesTitle',
      }),
    ).not.toBeInTheDocument()
    refreshShouldFail = false
    await user.click(
      screen.getByRole('button', { name: 'skill.skillManagement.detail.publishUpdate' }),
    )
    await waitFor(() => expect(mocks.publishSkillMutationFn).toHaveBeenCalledOnce())
  })

  it('cancels publishing from the referenced skill confirmation dialog', async () => {
    const user = userEvent.setup()
    mocks.skillDetail = createSkillDetail({ reference_count: 1 })
    mocks.skillReferencesQueryOptions.mockImplementation(() => ({
      queryFn: async () => ({
        data: [createAgentReference()],
      }),
    }))

    renderSkillDetailPage()

    await user.click(
      await screen.findByRole('button', {
        name: 'skill.skillManagement.detail.publishUpdate',
      }),
    )

    const publishDialog = await screen.findByRole('dialog', {
      name: 'skill.skillManagement.detail.publishReferencesTitle',
    })
    await user.click(within(publishDialog).getByRole('button', { name: 'common.operation.cancel' }))

    await waitFor(() => {
      expect(
        screen.queryByRole('dialog', {
          name: 'skill.skillManagement.detail.publishReferencesTitle',
        }),
      ).not.toBeInTheDocument()
    })
    expect(mocks.publishSkillMutationFn).not.toHaveBeenCalled()
  })

  it('opens the sidebar references panel from the file tree footer', async () => {
    const user = userEvent.setup()
    mocks.skillDetail = createSkillDetail({ reference_count: 1 })
    mocks.skillReferencesQueryOptions.mockImplementation(() => ({
      queryFn: async () => ({
        data: [createAgentReference({ display_name: 'Sidebar Agent', name: 'sidebar-agent' })],
      }),
    }))

    renderSkillDetailPage()

    await user.click(
      await screen.findByRole('button', {
        name: 'skill.skillManagement.detail.referencedBy:{"count":1}',
      }),
    )

    const referencesPopover = await screen.findByRole('dialog', {
      name: 'skill.skillManagement.detail.referencedBy:{"count":1}',
    })
    const sidebarReferenceLink = within(referencesPopover).getByRole('link', {
      name: /Sidebar Agent/,
    })
    expect(sidebarReferenceLink).toBeInTheDocument()
    expect(sidebarReferenceLink).toHaveAttribute('href', '/agents/agent-1/configure')
  })

  it('renders a non-interactive reference count when no agent uses the skill', async () => {
    mocks.skillDetail = createSkillDetail({ reference_count: 0 })
    mocks.skillReferencesQueryOptions.mockImplementation(() => ({
      queryFn: async () => ({ data: [] }),
    }))

    renderSkillDetailPage()

    const referenceCount = await screen.findByText(
      'skill.skillManagement.detail.referencedBy:{"count":0}',
    )
    expect(referenceCount).toBeInTheDocument()
    expect(
      screen.queryByRole('button', {
        name: 'skill.skillManagement.detail.referencedBy:{"count":0}',
      }),
    ).not.toBeInTheDocument()
  })

  it('uses the references query count when the cached sidebar reference count is stale', async () => {
    const queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false, staleTime: Infinity },
        mutations: { retry: false },
      },
    })
    const references = [
      createAgentReference({ display_name: 'Sidebar Agent', name: 'sidebar-agent' }),
    ]
    mocks.skillDetail = createSkillDetail({ reference_count: 0 })
    mocks.skillReferencesQueryOptions.mockImplementation(() => ({
      queryFn: async () => ({ data: references }),
    }))
    queryClient.setQueryData(
      consoleQueryKey('workspaces.current.skills.bySkillId.references.get', {
        params: { skill_id: 'skill-1' },
      }),
      { data: references },
    )

    renderSkillDetailPage({ queryClient })

    expect(
      await screen.findByRole('button', {
        name: 'skill.skillManagement.detail.referencedBy:{"count":1}',
      }),
    ).toBeInTheDocument()
  })

  it('reveals the remaining publish references on request', async () => {
    const user = userEvent.setup()
    const references = Array.from({ length: 11 }, (_, index) =>
      createAgentReference({
        agent_id: `agent-${index + 1}`,
        app_id: `app-${index + 1}`,
        display_name: `Reference ${index + 1}`,
        name: `reference-${index + 1}`,
      }),
    )
    mocks.skillDetail = createSkillDetail({ reference_count: references.length })
    mocks.skillReferencesQueryOptions.mockImplementation(() => ({
      queryFn: async () => ({ data: references }),
    }))

    renderSkillDetailPage()
    await user.click(
      await screen.findByRole('button', {
        name: 'skill.skillManagement.detail.publishUpdate',
      }),
    )

    const referenceList = await screen.findByTestId('skill-publish-reference-list')
    expect(within(referenceList).getAllByRole('link')).toHaveLength(5)
    expect(within(referenceList).queryByText('Reference 6')).not.toBeInTheDocument()

    await user.click(
      within(referenceList).getByRole('button', {
        name: 'skill.skillManagement.detail.showMoreReferences:{"count":6}',
      }),
    )

    expect(within(referenceList).getAllByRole('link')).toHaveLength(11)
  })

  it('renders selected version files in read-only mode and restores that version', async () => {
    const user = userEvent.setup()
    const version = createSkillVersion({
      id: 'version-1',
      version_name: 'Rollback target',
    })
    mocks.skillVersionsQueryOptions.mockImplementation(() => ({
      queryFn: async () => ({
        data: [version],
      }),
    }))
    mocks.skillVersionDetailQueryOptions.mockImplementation(() => ({
      queryFn: async () => ({
        ...version,
        files: [
          {
            id: 'version-file-1',
            path: 'SKILL.md',
            kind: 'file',
            storage: 'text',
            mime_type: 'text/markdown',
            content:
              '---\nname: github-actions-failure-debugging\ndescription: Old description.\nmetadata:\n  display-name: Rollback skill\n---\n# Rollback instructions\n',
            tool_file_id: null,
            size: 140,
            hash: 'version-hash-1',
          },
        ],
      }),
    }))

    renderSkillDetailPage()

    await user.click(
      await screen.findByRole('button', { name: 'skill.skillManagement.detail.versionHistory' }),
    )
    await user.click(await screen.findByRole('button', { name: /Rollback target/ }))

    expect(await screen.findByText(/Rollback instructions/)).toBeInTheDocument()

    await user.click(
      screen.getByRole('button', { name: 'skill.skillManagement.detail.restoreVersion' }),
    )
    await user.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', {
        name: 'skill.skillManagement.detail.restoreVersion',
      }),
    )

    await waitFor(() => expect(getVersionRequests('restore')).toHaveLength(1))
    expect(await getVersionRequests('restore')[0]!.clone().json()).toEqual({
      version_id: 'version-1',
      version_name: 'Rollback target',
    })
    await waitFor(() => {
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
      expect(
        screen.queryByRole('button', {
          name: 'skill.skillManagement.detail.restoreVersion',
        }),
      ).not.toBeInTheDocument()
    })
  })

  it('displays an unnamed version by its per-skill sequence number', async () => {
    const user = userEvent.setup()
    const version = createSkillVersion({
      id: 'version-2',
      version_number: 2,
      version_name: '',
      publish_note: 'Release note only',
    })
    mocks.skillVersionsQueryOptions.mockImplementation(() => ({
      queryFn: async () => ({
        data: [version],
      }),
    }))
    mocks.skillVersionDetailQueryOptions.mockImplementation(() => ({
      queryFn: async () => ({
        ...version,
        files: [
          {
            id: 'version-file-1',
            path: 'SKILL.md',
            kind: 'file',
            storage: 'text',
            mime_type: 'text/markdown',
            content:
              '---\nname: github-actions-failure-debugging\ndescription: Old description.\n---\n# Rollback instructions\n',
            tool_file_id: null,
            size: 120,
            hash: 'version-hash-1',
          },
        ],
      }),
    }))
    renderSkillDetailPage()

    await user.click(
      await screen.findByRole('button', { name: 'skill.skillManagement.detail.versionHistory' }),
    )
    await user.click(await screen.findByRole('button', { name: /#2/ }))

    expect(await screen.findByRole('button', { name: /#2/ })).toBeInTheDocument()
    expect(await screen.findByText(/Rollback instructions/)).toBeInTheDocument()

    await user.click(
      screen.getByRole('button', { name: 'skill.skillManagement.detail.restoreVersion' }),
    )
    await user.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', {
        name: 'skill.skillManagement.detail.restoreVersion',
      }),
    )

    await waitFor(() => expect(getVersionRequests('restore')).toHaveLength(1))
    expect(await getVersionRequests('restore')[0]!.clone().json()).toEqual({
      version_id: 'version-2',
      version_name: '',
    })
  })

  it('filters version history and returns to the current draft', async () => {
    const user = userEvent.setup()
    const namedVersion = createSkillVersion({
      id: 'version-1',
      is_latest: true,
      version_name: 'Named version',
    })
    const unnamedVersion = createSkillVersion({
      id: 'version-2',
      version_number: 2,
      version_name: '',
    })
    mocks.skillVersionsQueryOptions.mockImplementation(() => ({
      queryFn: async () => ({
        data: [namedVersion, unnamedVersion],
      }),
    }))

    renderSkillDetailPage()

    await user.click(
      await screen.findByRole('button', { name: 'skill.skillManagement.detail.versionHistory' }),
    )

    await screen.findByRole('region', { name: 'skill.skillManagement.detail.versions' })
    expect(screen.getAllByRole('button', { current: true })).toHaveLength(1)

    await user.click(
      screen.getByRole('button', {
        name: /workflowHistory\.versionHistory\.filter\.all/,
      }),
    )
    await user.click(
      await screen.findByText('workflowHistory.versionHistory.filter.onlyShowNamedVersions'),
    )

    expect(screen.queryByText('#2')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Named version/ })).toBeInTheDocument()

    const currentDraft = screen.getByRole('button', {
      name: 'skill.skillManagement.detail.currentDraft',
    })
    await user.click(currentDraft)
    expect(currentDraft).toHaveAttribute('aria-current', 'true')
  })

  it('renames a version title and publish note from the version menu', async () => {
    const user = userEvent.setup()
    const request = createDeferred()
    mocks.versionPatchMutationFn.mockReturnValueOnce(request.promise)
    const version = createSkillVersion({
      id: 'version-1',
      publish_note: 'Initial note',
      version_name: 'Initial version',
    })
    mocks.skillVersionsQueryOptions.mockImplementation(() => ({
      queryFn: async () => ({
        data: [version],
      }),
    }))
    const client = new QueryClient()
    const keyForVersion = (versionId: string) =>
      consoleQueryKey('workspaces.current.skills.bySkillId.versions.byVersionId.get', {
        params: { skill_id: 'skill-1', version_id: versionId },
      })
    client.setQueryData(keyForVersion('version-2'), createSkillVersion({ id: 'version-2' }))
    renderSkillDetailPage({ queryClient: client })

    await user.click(
      await screen.findByRole('button', { name: 'skill.skillManagement.detail.versionHistory' }),
    )
    await openVersionRowActions(user, 'Initial version')
    await user.click(await screen.findByText('skill.skillManagement.detail.nameThisVersion'))
    const dialog = await screen.findByRole('dialog')
    const [titleInput, noteInput] = within(dialog).getAllByRole('textbox')
    if (!titleInput || !noteInput) throw new Error('version info inputs not found')

    await user.clear(titleInput)
    await user.type(titleInput, 'Named version')
    await user.clear(noteInput)
    await user.type(noteInput, 'Release note')
    await user.click(
      within(dialog).getByRole('button', { name: 'skill.skillManagement.detail.publish' }),
    )

    await waitFor(() => {
      expect(mocks.versionPatchMutationFn).toHaveBeenCalledWith(
        expect.objectContaining({
          body: {
            publish_note: 'Release note',
            version_name: 'Named version',
          },
          params: {
            skill_id: 'skill-1',
            version_id: 'version-1',
          },
        }),
        expect.anything(),
      )
    })
    expect(titleInput).toBeDisabled()
    expect(noteInput).toBeDisabled()
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.close' }))
    await user.keyboard('{Escape}')
    expect(screen.getByRole('dialog')).toBe(dialog)
    const refresh = vi.spyOn(client, 'invalidateQueries')
    await act(async () => request.resolve())
    expect(refresh).toHaveBeenCalledWith({
      queryKey: expect.arrayContaining([
        expect.objectContaining({
          input: { params: { skill_id: 'skill-1', version_id: 'version-1' } },
        }),
      ]),
    })
    expect(client.getQueryState(keyForVersion('version-2'))?.isInvalidated).toBe(false)
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  async function openVersionHistoryForPendingTest() {
    const user = userEvent.setup()
    const version = createSkillVersion({ version_name: 'Target version' })
    mocks.skillVersionsQueryOptions.mockImplementation(() => ({
      queryFn: async () => ({ data: [version] }),
    }))
    mocks.skillVersionDetailQueryOptions.mockImplementation(() => ({
      queryFn: async () => ({ ...version, files: createSkillDetail().files }),
    }))
    renderSkillDetailPage()
    await user.click(
      await screen.findByRole('button', { name: 'skill.skillManagement.detail.versionHistory' }),
    )
    return user
  }

  async function verifyPendingAndRetryableConfirmDialog(
    user: ReturnType<typeof userEvent.setup>,
    action: 'restore' | 'delete',
    confirmLabel: string,
  ) {
    const dialog = await screen.findByRole('alertdialog')
    const confirm = within(dialog).getByRole('button', { name: confirmLabel })
    const cancel = within(dialog).getByRole('button', { name: 'common.operation.cancel' })
    let rejectRequest!: (error: Error) => void
    mocks.request.mockImplementationOnce(
      () =>
        new Promise((_, reject) => {
          rejectRequest = reject
        }),
    )
    await user.click(confirm)
    await waitFor(() => expect(confirm).toHaveAttribute('aria-disabled', 'true'))
    expect(cancel).toBeDisabled()
    await user.click(confirm)
    await user.click(cancel)
    await user.keyboard('{Escape}')
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
    expect(getVersionRequests(action)).toHaveLength(1)

    await act(async () => {
      rejectRequest(new Error('Request failed'))
    })
    await waitFor(() => expect(cancel).toBeEnabled())
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
    await user.click(confirm)
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
  }

  it('keeps restore button pending and retryable after failure', async () => {
    const confirmLabel = 'skill.skillManagement.detail.restoreVersion'
    const user = await openVersionHistoryForPendingTest()
    const trigger = await screen.findByRole('button', { name: confirmLabel })
    expect(trigger).toHaveAttribute('aria-haspopup', 'dialog')
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    await user.click(trigger)
    expect(trigger).toHaveAttribute('aria-expanded', 'true')
    await user.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', {
        name: 'common.operation.cancel',
      }),
    )
    await waitFor(() => expect(trigger).toHaveFocus())
    await user.click(trigger)
    await verifyPendingAndRetryableConfirmDialog(user, 'restore', confirmLabel)
    expect(getVersionRequests('restore')).toHaveLength(2)
  })

  it.each(['restore menu', 'delete menu'] as const)(
    'keeps %s pending and retryable after failure',
    async (entry) => {
      const action = entry === 'delete menu' ? 'delete' : 'restore'
      const confirmLabel =
        action === 'delete'
          ? 'common.operation.delete'
          : 'skill.skillManagement.detail.restoreVersion'
      const user = await openVersionHistoryForPendingTest()
      const row = (await screen.findByRole('button', { name: /Target version/ })).closest('li')!
      await user.click(within(row).getByRole('button', { name: 'common.operation.more' }))
      await user.click(await screen.findByRole('menuitem', { name: confirmLabel }))
      await verifyPendingAndRetryableConfirmDialog(user, action, confirmLabel)
      expect(getVersionRequests(action)).toHaveLength(2)
    },
  )
})
