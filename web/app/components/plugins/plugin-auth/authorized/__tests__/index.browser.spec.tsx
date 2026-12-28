import type { ComponentProps } from 'react'
import type { Credential } from '../../types'
import type { consoleClient } from '@/service/console'
import { useState } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { AppToaster } from '@/app/notifications/app-toaster'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { installFakeApi } from '@/test/fake-api'
import { AuthCategory, CredentialTypeEnum } from '../../types'
import Authorized from '../index'

const payload = { category: AuthCategory.tool, provider: 'test-provider' }
const params = { provider: 'test-provider' }
const credential = (overrides: Partial<Credential> = {}): Credential => ({
  id: 'credential-a',
  name: 'Primary key',
  provider: 'test-provider',
  credential_type: CredentialTypeEnum.API_KEY,
  is_default: false,
  credentials: { api_key: 'first-secret' },
  ...overrides,
})
const defaults = { pluginPayload: payload, credentials: [credential()] }
const trigger = () => page.getByRole('button', { name: /plugin.auth.authorization/ })
const confirmation = () =>
  page.getByRole('alertdialog', { name: 'datasetDocuments.list.delete.title' })
const editor = () => page.getByRole('dialog', { name: 'plugin.auth.useApiAuth' })
const allPermissions = ['credential.use', 'credential.create', 'credential.manage']

async function setup(
  props: Partial<ComponentProps<typeof Authorized>> = {},
  keys = allPermissions,
) {
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    queryClient: createConsoleQueryClient({ caches: createErrorToastCaches() }),
    workspacePermissionKeys: keys,
  })
  onTestFinished(() => queryClient.clear())
  const ui = (next: Partial<ComponentProps<typeof Authorized>>) => (
    <Providers>
      <Authorized {...defaults} {...next} />
      <AppToaster />
    </Providers>
  )
  const screen = await render(ui(props))
  return {
    rerender: (next: Partial<ComponentProps<typeof Authorized>>) => screen.rerender(ui(next)),
  }
}

function installCredentialApi() {
  const fake = installFakeApi({
    console: {
      workspaces: {
        current: {
          toolProvider: {
            builtin: {
              byProvider: {
                delete: { post: () => ({ result: 'success' }) },
                update: { post: () => ({ result: 'success' }) },
                add: {
                  post: () => ({ result: 'success', id: 'eae2d2af-4dba-476d-a54c-d212c8dbb07e' }),
                },
                defaultCredential: { post: () => ({ result: 'success' }) },
                credential: {
                  schema: {
                    byCredentialType: {
                      get: () => [
                        {
                          name: 'api_key',
                          label: { en_US: 'API Key' },
                          type: 'secret-input',
                          required: true,
                        },
                      ],
                    },
                  },
                },
                oauth: {
                  clientSchema: {
                    get: () => ({
                      schema: [],
                      is_oauth_custom_client_enabled: false,
                      is_system_oauth_params_exists: true,
                      redirect_uri: 'https://example.com/oauth/callback',
                    }),
                  },
                },
              },
            },
          },
        },
      },
    },
  })
  onTestFinished(fake)
  return fake.console.workspaces.current.toolProvider.builtin.byProvider
}
let api: ReturnType<typeof installCredentialApi>
beforeEach(() => {
  api = installCredentialApi()
})

it('selects usable credentials or the workspace default while leaving unavailable accounts unselected', async () => {
  function Selection() {
    const [selected, setSelected] = useState('Unselected')
    return (
      <>
        <Authorized
          {...defaults}
          credentials={[
            credential(),
            credential({
              id: 'oauth',
              name: 'OAuth account',
              credential_type: CredentialTypeEnum.OAUTH2,
              not_allowed_to_use: true,
            }),
          ]}
          extraAuthorizationItems={[
            credential({ id: '__workspace_default__', name: 'Workspace default' }),
          ]}
          onItemClick={setSelected}
          disableSetDefault
        />
        <output aria-label="Selected credential">{selected || 'Workspace default'}</output>
      </>
    )
  }
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    workspacePermissionKeys: allPermissions,
  })
  onTestFinished(() => queryClient.clear())
  await render(
    <Providers>
      <Selection />
    </Providers>,
  )
  await expect
    .element(trigger())
    .toHaveTextContent('2 plugin.auth.authorizations (1 plugin.auth.unavailable)')
  await trigger().click()
  await expect.element(page.getByText('API Keys', { exact: true })).toBeVisible()
  await expect.element(page.getByText('OAuth', { exact: true })).toBeVisible()
  await page.getByText('OAuth account', { exact: true }).click()
  await expect
    .element(page.getByRole('status', { name: 'Selected credential' }))
    .toHaveTextContent('Unselected')
  await page.getByText('Primary key', { exact: true }).click()
  await expect
    .element(page.getByRole('status', { name: 'Selected credential' }))
    .toHaveTextContent('credential-a')
  await page.getByText('Workspace default', { exact: true }).click()
  await expect
    .element(page.getByRole('status', { name: 'Selected credential' }))
    .toHaveTextContent('Workspace default')
  await expect
    .element(page.getByRole('button', { name: 'plugin.auth.setDefault' }))
    .not.toBeInTheDocument()
})

it('closes a controlled credential popover through its custom trigger', async () => {
  function Controlled() {
    const [open, setOpen] = useState(true)
    return (
      <Authorized
        {...defaults}
        isOpen={open}
        onOpenChange={setOpen}
        renderTrigger={(isOpen, props) => (
          <button {...props} type="button">
            {isOpen ? 'Hide credentials' : 'Show credentials'}
          </button>
        )}
      />
    )
  }
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    workspacePermissionKeys: allPermissions,
  })
  onTestFinished(() => queryClient.clear())
  await render(
    <Providers>
      <Controlled />
    </Providers>,
  )
  await expect.element(page.getByText('API Keys', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Hide credentials' }).click()
  await expect.element(page.getByText('API Keys', { exact: true })).not.toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: 'Show credentials' })).toHaveFocus()
})

it('cancels one deletion and confirms the new credential once after the owner changes its list', async () => {
  const pending =
    createDeferred<
      Awaited<
        ReturnType<
          typeof consoleClient.workspaces.current.toolProvider.builtin.byProvider.delete.post
        >
      >
    >()
  api.delete.post.mockReturnValue(pending.promise)
  const { rerender } = await setup()
  await trigger().click()
  await page.getByRole('button', { name: 'common.operation.delete' }).click()
  await confirmation().getByRole('button', { name: 'common.operation.cancel' }).click()
  await expect.element(confirmation()).not.toBeInTheDocument()
  expect(api.delete.post).not.toHaveBeenCalled()
  await rerender({ credentials: [credential({ id: 'credential-b', name: 'Backup key' })] })
  await trigger().click()
  await page.getByRole('button', { name: 'common.operation.delete' }).click()
  const confirm = confirmation().getByRole('button', { name: 'common.operation.confirm' })
  await confirm.click()
  await expect.element(confirm).toHaveAttribute('aria-disabled', 'true')
  await expect
    .poll(() => api.delete.post)
    .toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        params,
        body: { credential_id: 'credential-b' },
      }),
    )
  pending.resolve({ result: 'success' })
  await expect.element(confirmation()).not.toBeInTheDocument()
  await expect.element(page.getByText('common.api.actionSuccess', { exact: true })).toBeVisible()
})

it('serializes default-credential requests and accepts another action after completion', async () => {
  const pending =
    createDeferred<
      Awaited<
        ReturnType<
          typeof consoleClient.workspaces.current.toolProvider.builtin.byProvider.defaultCredential.post
        >
      >
    >()
  api.defaultCredential.post.mockReturnValueOnce(pending.promise)
  await setup()
  await trigger().click()
  const setDefault = page.getByRole('button', { name: 'plugin.auth.setDefault' })
  await setDefault.click()
  await setDefault.click()
  await expect
    .poll(() => api.defaultCredential.post)
    .toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ params, body: { id: 'credential-a' } }),
    )
  pending.resolve({ result: 'success' })
  await expect.element(page.getByText('common.api.actionSuccess', { exact: true })).toBeVisible()
  await setDefault.click()
  await expect.poll(() => api.defaultCredential.post.mock.calls.length).toBe(2)
})

it('submits an OAuth credential rename once until its update completes', async () => {
  const pending =
    createDeferred<
      Awaited<
        ReturnType<
          typeof consoleClient.workspaces.current.toolProvider.builtin.byProvider.update.post
        >
      >
    >()
  api.update.post.mockReturnValueOnce(pending.promise)
  await setup({ credentials: [credential({ credential_type: CredentialTypeEnum.OAUTH2 })] })
  await trigger().click()
  await page.getByRole('button', { name: 'common.operation.rename' }).click()
  await page.getByRole('textbox', { name: 'common.operation.rename' }).fill('Renamed account')
  await page.getByRole('button', { name: 'common.operation.save' }).click()
  await page.getByRole('button', { name: 'common.operation.rename' }).click()
  await page.getByRole('button', { name: 'common.operation.save' }).click()
  await expect
    .poll(() => api.update.post)
    .toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        params,
        body: { credential_id: 'credential-a', name: 'Renamed account' },
      }),
    )
  pending.resolve({ result: 'success' })
  await expect.element(page.getByText('common.api.actionSuccess', { exact: true })).toBeVisible()
})

it('discards an old edit draft and removes the credential opened in the new session', async () => {
  const { rerender } = await setup()
  await trigger().click()
  await page.getByRole('button', { name: 'common.operation.edit' }).click()
  await expect.element(editor().getByLabelText(/API Key/)).toHaveValue('first-secret')
  await editor()
    .getByRole('textbox', { name: 'plugin.auth.authorizationName' })
    .fill('Unsaved name')
  await editor().getByRole('button', { name: 'common.operation.cancel' }).click()
  await expect.element(editor()).not.toBeInTheDocument()
  await rerender({
    credentials: [
      credential({
        id: 'credential-b',
        name: 'Backup key',
        credentials: { api_key: 'second-secret' },
      }),
    ],
  })
  await trigger().click()
  await page.getByRole('button', { name: 'common.operation.edit' }).click()
  await expect.element(editor().getByLabelText(/API Key/)).toHaveValue('second-secret')
  await expect
    .element(editor().getByRole('textbox', { name: 'plugin.auth.authorizationName' }))
    .toHaveValue('Backup key')
  await editor().getByRole('button', { name: 'common.operation.remove' }).click()
  await confirmation().getByRole('button', { name: 'common.operation.confirm' }).click()
  await expect.element(confirmation()).not.toBeInTheDocument()
  await expect
    .poll(() => api.delete.post)
    .toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        params,
        body: { credential_id: 'credential-b' },
      }),
    )
})

it('saves edited key values with the credential identity after its popover closes', async () => {
  await setup()
  await trigger().click()
  await page.getByRole('button', { name: 'common.operation.edit' }).click()
  await editor()
    .getByLabelText(/API Key/)
    .fill('replacement-secret')
  await editor().getByRole('button', { name: 'common.operation.save' }).click()
  await expect.element(editor()).not.toBeInTheDocument()
  await expect
    .poll(() => api.update.post)
    .toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        params,
        body: {
          credential_id: 'credential-a',
          name: 'Primary key',
          credentials: { api_key: 'replacement-secret' },
        },
      }),
    )
})

it('creates a key through the dialog that outlives its credential popover', async () => {
  await setup({ credentials: [], canApiKey: true })
  await trigger().click()
  await page.getByRole('button', { name: 'plugin.auth.useApiAuth' }).click()
  await editor()
    .getByLabelText(/API Key/)
    .fill('new-secret')
  await editor().getByRole('button', { name: 'common.operation.save' }).click()
  await expect.element(editor()).not.toBeInTheDocument()
  await expect
    .poll(() => api.add.post)
    .toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        params,
        body: {
          credentials: { api_key: 'new-secret' },
          type: CredentialTypeEnum.API_KEY,
          name: '',
          visibility: 'all_team_members',
        },
      }),
    )
})

it('allows setting the default credential when only credential.use is granted', async () => {
  await setup({ canApiKey: true }, ['credential.use'])
  await trigger().click()
  const setDefault = page.getByRole('button', { name: 'plugin.auth.setDefault' })
  await expect.element(setDefault).toBeEnabled()
  for (const name of ['common.operation.edit', 'common.operation.delete', 'plugin.auth.useApiAuth'])
    await expect.element(page.getByRole('button', { name })).toBeDisabled()
  await setDefault.click()
  await expect
    .poll(() => api.defaultCredential.post)
    .toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        params,
        body: { id: 'credential-a' },
      }),
    )
})

it.each([
  {
    keys: ['credential.manage'],
    enabled: ['common.operation.edit', 'common.operation.delete'],
    disabled: ['plugin.auth.setDefault', 'plugin.auth.useApiAuth'],
  },
  {
    keys: ['credential.create'],
    enabled: ['plugin.auth.useApiAuth'],
    disabled: ['plugin.auth.setDefault', 'common.operation.edit', 'common.operation.delete'],
  },
  {
    keys: [],
    enabled: [],
    disabled: [
      'plugin.auth.setDefault',
      'common.operation.edit',
      'common.operation.delete',
      'plugin.auth.useApiAuth',
    ],
  },
])(
  'honors independently granted credential permissions without default access: $keys',
  async ({ keys, enabled, disabled }) => {
    await setup({ canApiKey: true }, keys)
    await trigger().click()
    for (const name of enabled)
      await expect.element(page.getByRole('button', { name })).toBeEnabled()
    for (const name of disabled)
      await expect.element(page.getByRole('button', { name })).toBeDisabled()
    expect(api.defaultCredential.post).not.toHaveBeenCalled()
  },
)

it('omits creation actions when the provider disallows custom credentials', async () => {
  await setup({ canApiKey: true, canOAuth: true, notAllowCustomCredential: true })
  await trigger().click()
  await expect.element(page.getByText('API Keys', { exact: true })).toBeVisible()
  await expect
    .element(page.getByRole('button', { name: 'plugin.auth.addApi' }))
    .not.toBeInTheDocument()
  await expect
    .element(page.getByRole('button', { name: /plugin.auth.addOAuth/ }))
    .not.toBeInTheDocument()
})
