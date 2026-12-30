import type { ComponentProps } from 'react'
import { createDialogHandle, Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useAtomValue } from 'jotai'
import { useRef, useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { DatasetApiKeyDialogContent } from '@/app/components/api-key/dataset-api-key-dialog-content'
import { useDatasetApiKeyMutations } from '@/app/components/api-key/use-dataset-api-key-mutations'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, installFakeApi } from '@/test/fake-api'
import { render } from '@/test/render-with-router'
import { hasPermission } from '@/utils/permission'
import { KnowledgeFsApiAccessDialogContent } from '../api-access-dialog'

function installApiAccessApi() {
  const fake = installFakeApi({
    console: {
      datasets: {
        apiKeys: {
          get: () => ({
            max_keys: 10,
            data: [
              {
                id: 'workspace-key',
                token: 'dataset-existing-secret',
                created_at: 1710000000,
                last_used_at: null,
                type: 'dataset',
                dataset_ids: [],
                knowledge_space_ids: [],
              },
            ],
          }),
        },
        apiBaseInfo: { get: () => ({ api_base_url: 'https://api.example.com/v1/' }) },
      },
    },
  })
  onTestFinished(fake)
  return fake
}

async function renderDialog(
  props: Omit<ComponentProps<typeof KnowledgeFsApiAccessDialogContent>, 'onOpenApiKeys'>,
  workspacePermissionKeys: string[] = ['dataset.api_key.manage'],
) {
  function Viewer() {
    const permissions = useAtomValue(workspacePermissionKeysAtom)
    const canManageApiKey = hasPermission(permissions, 'dataset.api_key.manage')
    const [apiAccessDialog] = useState(() => createDialogHandle())
    const [apiKeyDialog] = useState(() => createDialogHandle())
    const openerRef = useRef<HTMLButtonElement>(null)
    const apiKeyMutations = useDatasetApiKeyMutations()
    return (
      <>
        <DialogTrigger handle={apiAccessDialog} render={<button ref={openerRef} type="button" />}>
          Open API access
        </DialogTrigger>
        <Dialog handle={apiAccessDialog}>
          <KnowledgeFsApiAccessDialogContent
            {...props}
            onOpenApiKeys={() => {
              apiAccessDialog.close()
              apiKeyDialog.open(null)
            }}
          />
        </Dialog>
        <Dialog
          handle={apiKeyDialog}
          onOpenChange={(open, details) => {
            if (!open && details.reason !== 'imperative-action' && apiKeyMutations.pending)
              details.cancel()
          }}
        >
          <DatasetApiKeyDialogContent
            canManage={canManageApiKey}
            finalFocus={openerRef}
            mutations={apiKeyMutations}
          />
        </Dialog>
      </>
    )
  }
  const { wrapper: QueryProvider } = createConsoleQueryWrapper({ workspacePermissionKeys })
  return render(
    <QueryProvider>
      <Viewer />
    </QueryProvider>,
  )
}

describe('KnowledgeFsApiAccessDialog', () => {
  let fakeApi: ReturnType<typeof installApiAccessApi>
  beforeEach(async () => {
    await page.viewport(800, 700)
    fakeApi = installApiAccessApi()
  })

  // spec: knowledge-spaces/the-api-base-address-cannot-be-loaded
  it('shows why the endpoint is missing when the API base URL fails to load', async () => {
    fakeApi.use({
      console: {
        datasets: {
          apiBaseInfo: {
            get: () => {
              throw apiError({ status: 503, message: 'API gateway unavailable' })
            },
          },
        },
      },
    })
    const screen = await renderDialog({ status: 'active', knowledgeSpaceId: 'space-1' })

    await screen.getByRole('button', { name: 'Open API access' }).click()

    const dialog = screen.getByRole('dialog', { name: 'knowledgeSpace.apiAgentAccess' })
    // A message without a cataloged code gives way to the dialog's own text.
    await expect.element(dialog.getByText('dataset.unavailable')).toBeVisible()
    await expect.element(dialog.getByText('appApi.loading')).not.toBeInTheDocument()
  })

  it('moves from Service API details to workspace keys and reopens a fresh dialog', async () => {
    const user = userEvent
    const screen = await renderDialog({ status: 'active', knowledgeSpaceId: 'space-1' })
    const opener = screen.getByRole('button', { name: 'Open API access' })

    await opener.click()
    let serviceDialog = screen.getByRole('dialog', { name: 'knowledgeSpace.apiAgentAccess' })
    await expect.element(serviceDialog).toBeVisible()
    expect(serviceDialog.element().contains(document.activeElement)).toBe(true)
    await expect
      .element(serviceDialog.getByText('https://api.example.com/v1/knowledge-fs/spaces/space-1'))
      .toBeVisible()

    await user.click(serviceDialog.getByRole('button', { name: 'dataset.serviceApi.card.apiKey' }))
    await expect.element(serviceDialog).not.toBeInTheDocument()
    const keyDialog = screen.getByRole('dialog', { name: 'appApi.apiKeyModal.apiSecretKey' })
    await expect.element(keyDialog).toBeVisible()
    expect(keyDialog.element().contains(document.activeElement)).toBe(true)
    await expect.element(keyDialog.getByText('datas...cret')).toBeVisible()
    await expect
      .element(keyDialog.getByRole('button', { name: 'appApi.apiKeyModal.createNewSecretKey' }))
      .toBeEnabled()

    await user.keyboard('{Escape}')
    await expect.element(keyDialog).not.toBeInTheDocument()
    await expect.element(opener).toHaveFocus()

    await user.keyboard('{Enter}')
    serviceDialog = screen.getByRole('dialog', { name: 'knowledgeSpace.apiAgentAccess' })
    await expect.element(serviceDialog).toBeVisible()
    await expect
      .element(serviceDialog.getByText('https://api.example.com/v1/knowledge-fs/spaces/space-1'))
      .toBeVisible()
  })

  // spec: knowledge-spaces/api-access-is-turned-off
  it('shows inactive access without exposing workspace key management', async () => {
    const screen = await renderDialog({ status: 'inactive', knowledgeSpaceId: 'space-1' })
    await screen.getByRole('button', { name: 'Open API access' }).click()

    const dialog = screen.getByRole('dialog', { name: 'knowledgeSpace.apiAgentAccess' })
    await expect.element(dialog.getByText('knowledgeSpace.apiAccessInactive')).toBeVisible()
    await expect
      .element(dialog.getByRole('button', { name: 'dataset.serviceApi.card.apiKey' }))
      .not.toBeInTheDocument()
  })

  // spec: knowledge-spaces/member-cannot-manage-api-keys
  it('keeps the endpoint visible but makes key management read-only without permission', async () => {
    const screen = await renderDialog({ status: 'active', knowledgeSpaceId: 'space-1' }, [])
    await screen.getByRole('button', { name: 'Open API access' }).click()

    const dialog = screen.getByRole('dialog', { name: 'knowledgeSpace.apiAgentAccess' })
    await expect.element(dialog.getByText('knowledgeSpace.settings.viewOnly')).toBeVisible()
    await expect
      .element(dialog.getByText('https://api.example.com/v1/knowledge-fs/spaces/space-1'))
      .toBeVisible()
    await expect
      .element(dialog.getByRole('button', { name: 'dataset.serviceApi.card.apiKey' }))
      .not.toBeInTheDocument()
  })
})
