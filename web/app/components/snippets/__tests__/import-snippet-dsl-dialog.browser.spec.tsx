import type { SnippetWorkflowResponse } from '@dify/contracts/api/console/snippets/types.gen'
import type { TestNavigation } from '@/test/next-navigation'
import { Toaster } from '@langgenius/dify-ui/toast'
import { useState } from 'react'
import { onTestFinished } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import SnippetCreateButton from '@/app/components/snippet-list/components/snippet-create-button'
import { importedSnippetDraft } from '@/app/components/workflow/utils/imported-draft'
import { manager, toast } from '@/app/notifications'
import { TEST_SNIPPET_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { apiError, installFakeApi } from '@/test/fake-api'
import { createSnippetImportResponseFixture } from '@/test/fixtures/snippet'
import { createTestNavigation } from '@/test/next-navigation'
import ImportSnippetDSLDialog from '../import-snippet-dsl-dialog'

let navigation: TestNavigation

function DirectDialog() {
  const [open, setOpen] = useState(true)
  return <ImportSnippetDSLDialog isOpen={open} onClose={() => setOpen(false)} />
}

async function setup({ permissions = ['snippets.create_and_modify'], direct = false } = {}) {
  const { wrapper: Providers } = createConsoleQueryWrapper({ workspacePermissionKeys: permissions })
  navigation = createTestNavigation({ url: '/snippets' })
  await render(
    <Providers>
      <Toaster toastManager={manager} />
      {direct ? <DirectDialog /> : <SnippetCreateButton />}
    </Providers>,
    { wrapper: navigation.NavigationProvider },
  )
  if (!direct) {
    await page.getByRole('button', { name: 'snippet.create', exact: true }).click()
    await page.getByRole('menuitem', { name: 'snippet.importDSLFile' }).click()
  }
  const dialog = page.getByRole('dialog', { name: 'snippet.importDialogTitle' })
  await expect.element(dialog).toBeVisible()
  return dialog
}

async function upload(dialog: ReturnType<typeof page.getByRole>) {
  // The file input is intentionally hidden behind the native Browse action.
  await userEvent.upload(
    dialog.element().querySelector<HTMLInputElement>('input[type="file"]')!,
    new File(['name: snippet'], 'snippet.yml', { type: 'application/yaml' }),
  )
  await expect.element(dialog.getByRole('group', { name: 'snippet.yml' })).toBeVisible()
}

const workspaceTool = {
  id: 'shared',
  data: { type: 'tool', credential_source: 'workspace', credential_id: 'shared-key' },
}

function importedDraft(withAppUser = false): SnippetWorkflowResponse {
  const personalTool = {
    id: 'personal',
    data: {
      type: 'tool',
      credential_source: 'end_user',
      end_user_auth: { allowed_credential_types: ['api-key'], purpose: 'Read documents' },
      test_credential_id: 'test-key',
    },
  }
  return {
    id: 'workflow-1',
    hash: 'imported-hash',
    graph: { nodes: withAppUser ? [personalTool, workspaceTool] : [workspaceTool], edges: [] },
    input_fields: [{ variable: 'query' }],
    conversation_variables: [],
    environment_variables: [],
    rag_pipeline_variables: [],
    features: {},
    created_at: 0,
    updated_at: 0,
    marked_comment: '',
    marked_name: '',
    tool_published: false,
    version: 'draft',
  }
}

function installImportApi() {
  const fake = installFakeApi({
    console: {
      snippets: {
        bySnippetId: {
          workflows: {
            draft: {
              get: () => importedDraft(),
              post: () => ({ result: 'success', hash: 'saved-hash', updated_at: 1 }),
            },
          },
        },
      },
      workspaces: {
        current: {
          customizedSnippets: {
            imports: {
              post: () => createSnippetImportResponseFixture(),
              byImportId: { confirm: { post: () => createSnippetImportResponseFixture() } },
            },
          },
        },
      },
    },
  })
  onTestFinished(fake)
  return {
    imports: fake.console.workspaces.current.customizedSnippets.imports,
    draft: fake.console.snippets.bySnippetId.workflows.draft,
  }
}
let imports: ReturnType<typeof installImportApi>['imports']
let draft: ReturnType<typeof installImportApi>['draft']
beforeEach(() => {
  vi.resetAllMocks()
  const api = installImportApi()
  imports = api.imports
  draft = api.draft
})
afterEach(() => toast.dismiss())

// spec: credential-management/import-tools-into-a-knowledge-pipeline-or-snippet
it('imports a DSL URL without rewriting a workspace-only draft', async () => {
  const dialog = await setup()
  await dialog.getByRole('tab', { name: 'snippet.importFromDSLUrl' }).click()
  await dialog.getByRole('textbox', { name: 'DSL URL' }).fill('https://example.com/snippet.yml')
  await dialog.getByRole('button', { name: 'common.operation.create' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  expect(imports.post).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      body: { mode: 'yaml-url', yaml_url: 'https://example.com/snippet.yml' },
    }),
  )
  expect(navigation.router.push).toHaveBeenCalledExactlyOnceWith(
    `/snippets/${TEST_SNIPPET_ID}/orchestrate`,
  )
  expect(draft.get).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({ params: { snippet_id: TEST_SNIPPET_ID } }),
  )
  expect(draft.post).not.toHaveBeenCalled()
  expect(importedSnippetDraft.take(TEST_SNIPPET_ID)).toEqual(importedDraft())
})

// spec: credential-management/import-tools-into-a-knowledge-pipeline-or-snippet
it('resets only imported App user tools after version confirmation and before navigating', async () => {
  draft.get.mockResolvedValueOnce(importedDraft(true))
  const save = createDeferred()
  draft.post.mockImplementationOnce(async () => {
    await save.promise
    return { result: 'success', hash: 'saved-hash', updated_at: 1 }
  })
  imports.post.mockResolvedValue(
    createSnippetImportResponseFixture({
      status: 'pending',
      snippet_id: null,
      imported_dsl_version: '0.9.0',
    }),
  )
  imports.byImportId.confirm.post.mockResolvedValue(
    createSnippetImportResponseFixture({
      status: 'completed-with-warnings',
    }),
  )
  const dialog = await setup()
  await upload(dialog)
  await dialog.getByRole('button', { name: 'common.operation.create' }).click()
  const confirmation = page.getByRole('alertdialog', { name: 'snippet.dslVersionMismatchTitle' })
  await expect.element(confirmation).toBeVisible()
  await expect.element(confirmation.getByText('0.9.0', { exact: true })).toBeVisible()
  await expect.element(confirmation.getByText('1.0.0', { exact: true })).toBeVisible()
  expect(imports.post).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({ body: { mode: 'yaml-content', yaml_content: 'name: snippet' } }),
  )
  expect(navigation.router.push).not.toHaveBeenCalled()
  expect(draft.get).not.toHaveBeenCalled()
  const confirm = confirmation.getByRole('button', { name: 'common.operation.confirm' })
  await confirm.click()
  try {
    await expect.poll(() => draft.post.mock.calls.length).toBe(1)
    await expect.element(confirm).toBeDisabled()
    expect(navigation.router.push).not.toHaveBeenCalled()
  } finally {
    save.resolve()
  }
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(confirmation).not.toBeInTheDocument()
  expect(imports.byImportId.confirm.post).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({ params: { import_id: 'import-1' } }),
  )
  expect(importedSnippetDraft.take(TEST_SNIPPET_ID)).toMatchObject({
    hash: 'saved-hash',
    updated_at: 1,
    graph: { nodes: [{ data: { credential_source: 'workspace' } }, workspaceTool] },
  })
  expect(draft.post).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      params: { snippet_id: TEST_SNIPPET_ID },
      body: {
        hash: 'imported-hash',
        input_fields: [{ variable: 'query' }],
        graph: {
          nodes: [
            { id: 'personal', data: { type: 'tool', credential_source: 'workspace' } },
            workspaceTool,
          ],
          edges: [],
        },
      },
    }),
  )
  expect(navigation.router.push).toHaveBeenCalledExactlyOnceWith(
    `/snippets/${TEST_SNIPPET_ID}/orchestrate`,
  )
})

it('opens the imported snippet even if saving its workspace authorization fails', async () => {
  draft.get.mockResolvedValueOnce(importedDraft(true))
  draft.post.mockRejectedValueOnce(apiError({ status: 400, message: 'Draft save failed' }))
  const dialog = await setup()
  await upload(dialog)
  await dialog.getByRole('button', { name: 'common.operation.create' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(page.getByText('Draft save failed').first()).toBeVisible()
  expect(navigation.router.push).toHaveBeenCalledExactlyOnceWith(
    `/snippets/${TEST_SNIPPET_ID}/orchestrate`,
  )
  expect(imports.post).toHaveBeenCalledOnce()
  expect(importedSnippetDraft.take(TEST_SNIPPET_ID)).toBeUndefined()
})

async function setupInvalidDslRetry(step: 'import' | 'confirm') {
  const error = apiError({ status: 400, code: 'INVALID_DSL', message: 'Invalid DSL' })
  imports.post.mockResolvedValue(
    createSnippetImportResponseFixture({ status: 'pending', snippet_id: null }),
  )
  if (step === 'import') imports.post.mockRejectedValueOnce(error)
  else imports.byImportId.confirm.post.mockRejectedValueOnce(error)
  const dialog = await setup()
  await upload(dialog)
  await dialog.getByRole('button', { name: 'common.operation.create' }).click()
  return dialog
}

it('shows the HTTP import error while preserving the import for retry', async () => {
  const dialog = await setupInvalidDslRetry('import')
  await expect.element(page.getByText('Invalid DSL', { exact: true }).first()).toBeVisible()
  await expect.element(dialog.getByRole('group', { name: 'snippet.yml' })).toBeVisible()
  expect(navigation.router.push).not.toHaveBeenCalled()
})

it('shows the HTTP confirm error while preserving the import for retry', async () => {
  const dialog = await setupInvalidDslRetry('confirm')
  await page.getByRole('button', { name: 'common.operation.confirm' }).click()
  await expect.element(page.getByText('Invalid DSL', { exact: true }).first()).toBeVisible()
  const confirmation = page.getByRole('alertdialog', {
    name: 'snippet.dslVersionMismatchTitle',
  })
  expect(document.querySelectorAll('[role="presentation"][data-open]')).toHaveLength(1)
  await expect
    .element(confirmation.getByRole('button', { name: 'common.operation.confirm' }))
    .toBeEnabled()
  await confirmation.getByRole('button', { name: 'common.operation.cancel' }).click()
  await expect.element(confirmation).not.toBeInTheDocument()
  await expect.element(dialog.getByRole('group', { name: 'snippet.yml' })).toBeVisible()
  expect(navigation.router.push).not.toHaveBeenCalled()
})

it('disables a direct import without create permission even with a URL entered', async () => {
  const dialog = await setup({ permissions: [], direct: true })
  await dialog.getByRole('tab', { name: 'snippet.importFromDSLUrl' }).click()
  await dialog.getByRole('textbox', { name: 'DSL URL' }).fill('https://example.com/snippet.yml')
  await expect
    .element(dialog.getByRole('button', { name: 'common.operation.create' }))
    .toBeDisabled()
  expect(imports.post).not.toHaveBeenCalled()
})

it('ignores late pending import responses after the dialog is dismissed or reopened', async () => {
  let resolveFirstImport!: (value: ReturnType<typeof createSnippetImportResponseFixture>) => void
  imports.post.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        resolveFirstImport = resolve
      }),
  )

  const dialog = await setup()
  await upload(dialog)
  await dialog.getByRole('button', { name: 'common.operation.create' }).click()
  await expect.poll(() => imports.post.mock.calls.length).toBe(1)

  await dialog.getByRole('button', { name: 'common.operation.close' }).click()
  await expect.element(dialog).not.toBeInTheDocument()

  // Reopen the importer as a fresh session before the dismissed request settles
  await page.getByRole('button', { name: 'snippet.create', exact: true }).click()
  await page.getByRole('menuitem', { name: 'snippet.importDSLFile' }).click()
  const reopenedDialog = page.getByRole('dialog', { name: 'snippet.importDialogTitle' })
  await expect.element(reopenedDialog).toBeVisible()

  resolveFirstImport(
    createSnippetImportResponseFixture({
      id: 'stale-import',
      status: 'pending',
      snippet_id: null,
      imported_dsl_version: '0.8.0',
    }),
  )

  await Promise.resolve()
  await Promise.resolve()
  await expect
    .element(page.getByRole('alertdialog', { name: 'snippet.dslVersionMismatchTitle' }))
    .not.toBeInTheDocument()
  expect(navigation.router.push).not.toHaveBeenCalled()
})
