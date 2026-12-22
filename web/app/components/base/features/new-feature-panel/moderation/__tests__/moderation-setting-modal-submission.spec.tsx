import type { ApiBasedExtensionResponse } from '@dify/contracts/api/console/api-based-extension/types.gen'
import type { ComponentProps } from 'react'
import type { ModerationConfig } from '@/models/debug'
import type { ConsoleClient } from '@/service/console'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutUrlState } from '@/test/console/query-data'
import { createNuqsTestRenderer } from '@/test/nuqs-testing'
import FormContent from '../moderation-setting-modal'

function ModerationSettingModal({
  onCancel,
  ...props
}: ComponentProps<typeof FormContent> & { onCancel: () => void }) {
  return (
    <Dialog
      defaultOpen
      onOpenChange={(open) => {
        if (!open) onCancel()
      }}
    >
      <DialogContent>
        <FormContent {...props} />
      </DialogContent>
    </Dialog>
  )
}

const { getExtensions, createExtension } = vi.hoisted(() => ({
  getExtensions: vi.fn<ConsoleClient['apiBasedExtension']['get']>(),
  createExtension: vi.fn<ConsoleClient['apiBasedExtension']['post']>(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  const { createConsoleQuery } = await import('@/test/console/create-console-query')
  const consoleClient = new Proxy(actual.consoleClient, {
    get(target, property, receiver) {
      if (property === 'apiBasedExtension') {
        return {
          get: getExtensions,
          post: createExtension,
          byId: target.apiBasedExtension.byId,
        }
      }
      return Reflect.get(target, property, receiver)
    },
  })
  return {
    ...actual,
    consoleClient,
    consoleQuery: withConsoleResponses(createConsoleQuery(consoleClient), {
      'codeBasedExtension.get': () => ({ data: [] }),
      'workspaces.current.modelProviders.get': () => ({ data: [] }),
    }),
  }
})

const existingExtension: ApiBasedExtensionResponse = {
  id: 'existing-extension',
  name: 'Existing API',
  api_endpoint: 'https://existing.example.test',
  api_key: 'existing-secret',
}
const newExtension: ApiBasedExtensionResponse = {
  id: 'new-extension',
  name: 'New API',
  api_endpoint: 'https://new.example.test',
  api_key: 'new-secret',
}
const moderation: ModerationConfig = {
  enabled: true,
  type: 'api',
  config: {
    api_based_extension_id: existingExtension.id,
    inputs_config: { enabled: true },
    outputs_config: { enabled: false },
  },
}
const childDialogName = 'common.apiBasedExtension.modal.title'
const outputLabel = 'appDebug.feature.moderation.modal.content.output'

const onUrlUpdate = vi.fn()
const renderWithConsoleQuery = createNuqsTestRenderer(
  renderWithConsoleQueryWithoutUrlState,
  () => ({ onUrlUpdate }),
)

const renderModal = async () => {
  const onSave = vi.fn()
  const onCancel = vi.fn()
  await act(async () => {
    renderWithConsoleQuery(
      <ModerationSettingModal data={moderation} onSave={onSave} onCancel={onCancel} />,
    )
  })
  return { onSave, onCancel }
}

const openExtensionForm = async (
  user: ReturnType<typeof userEvent.setup>,
  apiKey = 'new-secret',
) => {
  await user.click(await screen.findByRole('button', { name: /Existing API/ }))
  await user.click(await screen.findByRole('button', { name: 'common.operation.add' }))
  const dialog = await screen.findByRole('dialog', { name: childDialogName })
  await user.type(
    within(dialog).getByRole('textbox', { name: 'common.apiBasedExtension.modal.name.title' }),
    newExtension.name,
  )
  await user.type(
    within(dialog).getByRole('textbox', {
      name: 'common.apiBasedExtension.modal.apiEndpoint.title',
    }),
    newExtension.api_endpoint,
  )
  await user.type(
    within(dialog).getByRole('textbox', { name: 'common.apiBasedExtension.modal.apiKey.title' }),
    apiKey,
  )
  return dialog
}

beforeEach(() => {
  getExtensions.mockResolvedValue([existingExtension])
  createExtension.mockReset()
})

async function setupPendingExtensionSubmission() {
  const user = userEvent.setup()
  let resolveCreation!: (response: ApiBasedExtensionResponse) => void
  let rejectCreation!: (error: Error) => void
  const creation = new Promise<ApiBasedExtensionResponse>((resolve, reject) => {
    resolveCreation = resolve
    rejectCreation = reject
  })
  createExtension.mockReturnValue(creation)
  const { onSave, onCancel } = await renderModal()
  await user.click(screen.getByRole('switch', { name: outputLabel }))
  const dialog = await openExtensionForm(user)
  const childSave = within(dialog).getByRole('button', { name: 'common.operation.save' })

  await user.click(childSave)

  await waitFor(() => expect(createExtension).toHaveBeenCalledTimes(1))
  expect(createExtension.mock.calls[0]?.[0]).toEqual({
    body: {
      name: newExtension.name,
      api_endpoint: newExtension.api_endpoint,
      api_key: newExtension.api_key,
    },
  })
  expect(childSave).toBeDisabled()
  expect(onSave).not.toHaveBeenCalled()
  expect(onCancel).not.toHaveBeenCalled()
  return { user, dialog, childSave, onSave, onCancel, resolveCreation, rejectCreation }
}

async function saveModerationAndVerify(
  user: ReturnType<typeof userEvent.setup>,
  onSave: ReturnType<typeof vi.fn>,
  onCancel: ReturnType<typeof vi.fn>,
) {
  expect(onSave).not.toHaveBeenCalled()
  expect(onCancel).not.toHaveBeenCalled()
  expect(screen.getByRole('button', { name: /Existing API/ })).toBeInTheDocument()
  expect(screen.getByRole('switch', { name: outputLabel })).toBeChecked()
  await user.click(screen.getByRole('button', { name: 'common.operation.save' }))
  expect(onSave).toHaveBeenCalledExactlyOnceWith({
    ...moderation,
    config: {
      ...moderation.config,
      outputs_config: { enabled: true, preset_response: '' },
    },
  })
}

it('preserves the moderation draft while a nested extension submission is pending and after success', async () => {
  const { user, onSave, onCancel, resolveCreation } = await setupPendingExtensionSubmission()
  await act(async () => resolveCreation(newExtension))
  await waitFor(() =>
    expect(screen.queryByRole('dialog', { name: childDialogName })).not.toBeInTheDocument(),
  )
  await saveModerationAndVerify(user, onSave, onCancel)
})

it('preserves the moderation draft while a nested extension submission is pending and after failure', async () => {
  const { user, dialog, childSave, onSave, onCancel, rejectCreation } =
    await setupPendingExtensionSubmission()
  await act(async () => rejectCreation(new Error('Creation failed')))
  await waitFor(() => expect(childSave).toBeEnabled())
  expect(screen.getByRole('dialog', { name: childDialogName })).toBeInTheDocument()
  await user.click(within(dialog).getByRole('button', { name: 'common.operation.cancel' }))
  await saveModerationAndVerify(user, onSave, onCancel)
})

it('keeps nested extension validation and resubmission from submitting the moderation draft', async () => {
  const user = userEvent.setup()
  createExtension.mockResolvedValue(newExtension)
  const { onSave, onCancel } = await renderModal()
  const dialog = await openExtensionForm(user, 'a')

  await user.click(within(dialog).getByRole('button', { name: 'common.operation.save' }))

  expect(
    await within(dialog).findByText('common.apiBasedExtension.modal.apiKey.lengthError'),
  ).toBeInTheDocument()
  expect(createExtension).not.toHaveBeenCalled()
  expect(onSave).not.toHaveBeenCalled()
  expect(onCancel).not.toHaveBeenCalled()
  const apiKey = within(dialog).getByRole('textbox', {
    name: 'common.apiBasedExtension.modal.apiKey.title',
  })
  await user.clear(apiKey)
  await user.type(apiKey, newExtension.api_key)
  await user.click(within(dialog).getByRole('button', { name: 'common.operation.save' }))

  await waitFor(() =>
    expect(screen.queryByRole('dialog', { name: childDialogName })).not.toBeInTheDocument(),
  )
  expect(createExtension).toHaveBeenCalledTimes(1)
  expect(onSave).not.toHaveBeenCalled()
  expect(onCancel).not.toHaveBeenCalled()
  expect(screen.getByRole('button', { name: /Existing API/ })).toBeInTheDocument()
})
