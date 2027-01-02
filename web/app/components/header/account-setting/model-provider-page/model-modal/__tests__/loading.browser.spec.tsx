import type { CredentialDialogPayload } from '../handle'
import { render } from 'vitest-browser-react'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { setupFakeApi } from '@/test/fake-api'
import { createCredentialProvider, credential } from '../../__tests__/credential-test-env'
import { FormTypeEnum } from '../../declarations'
import { ModelCredentialDialog } from '../dialog'
import { modelCredentialDialog } from '../handle'

const code = vi.hoisted(() => ({ load: Promise.resolve() }))
// boundary: holds back the form's code chunk, which the browser would load at once.
vi.mock('../lazy-form', async (importOriginal) => {
  const { preloadable } = await import('../../preloadable')
  return {
    ...(await importOriginal<typeof import('../lazy-form')>()),
    CredentialForm: preloadable(async () => {
      await code.load
      return import('../credential-form')
    }),
  }
})

const fake = setupFakeApi({
  console: {
    workspaces: {
      current: {
        modelProviders: {
          byProvider: {
            credentials: { get: () => ({ credentials: { api_key: 'masked' } }) },
          },
        },
      },
    },
  },
})

const i18n = (text: string) => ({ en_US: text, zh_Hans: text })
const option = (value: string) => ({ label: i18n(value), value, show_on: [] })

// OpenAI's protocol field carries a description, and three radio options stack.
const openAI = createCredentialProvider({
  provider: 'openai',
  provider_credential_schema: {
    credential_form_schemas: [
      {
        name: 'api_protocol',
        variable: 'api_protocol',
        label: i18n('Protocol'),
        type: FormTypeEnum.select,
        required: false,
        show_on: [],
        options: [option('chat'), option('responses')],
      },
      {
        name: 'region',
        variable: 'region',
        label: i18n('Region'),
        type: FormTypeEnum.radio,
        required: true,
        default: 'us',
        show_on: [],
        options: [option('us'), option('eu'), option('asia')],
      },
      {
        name: 'stream',
        variable: 'stream',
        label: i18n('Stream'),
        type: FormTypeEnum.boolean,
        required: false,
        show_on: [],
      },
      {
        name: 'api_key',
        variable: 'api_key',
        label: i18n('API key'),
        type: FormTypeEnum.secretInput,
        required: true,
        show_on: [],
      },
    ],
  },
})

async function setup(payload: CredentialDialogPayload) {
  const { queryClient, wrapper: Wrapper } = createConsoleQueryWrapper({
    workspacePermissionKeys: ['credential.use', 'credential.create', 'credential.manage'],
  })
  seedModelProviderQueries(queryClient)
  const screen = await render(
    <Wrapper>
      <ModelCredentialDialog />
    </Wrapper>,
  )
  modelCredentialDialog.openWithPayload(payload)
  return screen
}

// The layout height, which the opening transition does not scale.
const heightOf = (element: Element) => (element as HTMLElement).offsetHeight

it('opens with its header and close button before the form code has loaded', async () => {
  const load = createDeferred<void>()
  code.load = load.promise
  const screen = await setup({ type: 'provider-credential', provider: openAI })
  const dialog = screen.getByRole('dialog', { name: /apiKeyModal.title/ })
  await expect.element(dialog).toBeVisible()
  await expect.element(screen.getByRole('button', { name: 'common.operation.close' })).toBeEnabled()
  await expect.element(screen.getByRole('status', { name: 'common.loading' })).toBeVisible()
  await expect.element(screen.getByRole('textbox')).not.toBeInTheDocument()
  await expect.element(screen.getByRole('button', { name: 'common.operation.save' })).toBeDisabled()
  const opened = dialog.element()

  load.resolve()
  await expect.element(screen.getByLabelText(/API key/)).toBeVisible()
  // The same popup stays mounted, so its opening transition is not restarted.
  expect(dialog.element()).toBe(opened)
})

it('keeps its height when the saved values arrive', async () => {
  code.load = Promise.resolve()
  const saved = createDeferred<{ credentials: Record<string, string> }>()
  fake.console.workspaces.current.modelProviders.byProvider.credentials.get.mockReturnValueOnce(
    saved.promise,
  )
  const screen = await setup({ type: 'provider-credential', provider: openAI, credential })
  const status = screen.getByRole('status', { name: 'common.loading' })
  await expect.element(status).toBeVisible()
  const skeletonHeight = heightOf(status.element())

  saved.resolve({ credentials: { api_key: 'masked' } })
  const key = screen.getByLabelText(/API key/)
  await expect.element(key).toHaveValue('masked')
  expect(heightOf(key.element().closest('form')!)).toBe(skeletonHeight)
})
