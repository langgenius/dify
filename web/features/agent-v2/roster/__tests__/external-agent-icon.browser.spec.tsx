import type { ExternalAgentAssetResponse } from '@dify/contracts/api/console/external-agents/types.gen'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { createInstance } from 'i18next'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { uploadImage as selectImageFile } from '@/app/components/base/icon-picker/__tests__/upload-image'
import { emojiCatalogOptions } from '@/app/components/base/icon-picker/emoji-data'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import app from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import {
  createExternalAgentAsset,
  createExternalAgentCapabilities,
  createExternalAgentDetail,
} from '@/test/console/external-agents'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createGifFile } from '@/test/fixtures/image-files'
import { createTestNavigation } from '@/test/next-navigation'
import { ExternalRoster } from '../external-roster'

vi.unmock('react-i18next')

const uploadedIconId = '88888888-8888-4888-8888-888888888888'
let asset: ExternalAgentAssetResponse
const api = setupFakeApi({
  console: {
    files: {
      upload: {
        post: ({ body: { file } }) => {
          if (!(file instanceof File)) throw new TypeError('Expected a native icon File upload')
          return { id: uploadedIconId, name: file.name, size: file.size }
        },
      },
    },
    tags: { get: () => [] },
    externalAgents: {
      capabilities: { get: () => createExternalAgentCapabilities() },
      get: (input) => {
        const query = input?.query
        const items = query?.enabled === false ? [] : [asset]
        return {
          items,
          page: query?.page ?? 1,
          limit: query?.limit ?? 20,
          total: items.length,
          enabled_count: 1,
          disabled_count: 0,
        }
      },
      byAgentId: {
        get: () => createExternalAgentDetail({ asset }),
        info: {
          patch: ({ body }) => {
            asset = { ...asset, ...body.changes, metadata_revision: asset.metadata_revision + 1 }
            return asset
          },
        },
      },
    },
  },
})

const uploadImage = () => api.console.files.upload.post
const info = () => api.console.externalAgents.byAgentId.info.patch

const card = () =>
  page.getByRole('listitem', { name: 'Contract Review Agent', exact: true, includeHidden: true })
const edit = () => page.getByRole('dialog', { name: 'Edit info', exact: true })
const avatar = () => edit().getByRole('button', { name: 'Change agent icon', exact: true })
const picker = () => page.getByRole('dialog', { name: 'Choose icon', exact: true })

async function setup() {
  await page.viewport(1223, 772)
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { agentRoster, app, common } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper({
    currentWorkspace: { role: 'owner' },
  })
  queryClient.setQueryData(emojiCatalogOptions.queryKey, [
    {
      id: 'faces',
      label: 'Faces',
      items: [
        { emoji: '😀', label: 'Grinning face', version: 1 },
        { emoji: '😎', label: 'Cool face', version: 1 },
      ],
    },
  ])
  onTestFinished(() => queryClient.clear())
  const { NavigationProvider } = createTestNavigation({ url: '/agents?agent_type=external' })
  const rendered = await render(
    <QueryProvider>
      <NavigationProvider>
        <NuqsTestingAdapter hasMemory>
          <I18nextProvider i18n={i18n}>
            <ExternalRoster guideDialog={createDialogHandle()} />
          </I18nextProvider>
        </NuqsTestingAdapter>
      </NavigationProvider>
    </QueryProvider>,
  )
  await expect.element(card()).toBeVisible()
  return rendered
}

async function openEdit() {
  await card().hover()
  await card()
    .getByRole('button', { name: 'More actions for Contract Review Agent', exact: true })
    .click()
  await page.getByRole('menuitem', { name: 'Edit info', exact: true }).click()
  await expect.element(edit()).toBeVisible()
}

async function chooseCoolGreen() {
  await picker().getByRole('combobox', { name: 'Search emoji...', exact: true }).fill('Cool face')
  await picker().getByRole('gridcell', { name: 'Cool face', exact: true }).click()
  await picker().getByRole('radio', { name: 'Green', exact: true }).click()
}

beforeEach(() => {
  asset = createExternalAgentAsset({ icon_type: 'emoji', icon: '😀', icon_background: '#FEF3F2' })
})

it('keeps nested emoji drafts local, discards both cancellation scopes, and commits emoji and background on Save', async () => {
  await setup()
  await openEdit()
  await avatar().click()
  await expect.element(picker().getByRole('tab', { name: 'Image', exact: true })).toBeVisible()
  await chooseCoolGreen()
  await userEvent.keyboard('{Escape}')
  await expect.element(picker()).not.toBeInTheDocument()
  await expect.element(edit()).toBeVisible()
  await expect.element(avatar()).toHaveFocus()
  await expect.element(avatar().getByText('😀', { exact: true })).toBeVisible()
  await avatar().click()
  await expect.element(picker().getByRole('radio', { name: 'Red', exact: true })).toBeChecked()
  await chooseCoolGreen()
  await picker().getByRole('button', { name: 'OK', exact: true }).click()
  await expect.element(picker()).not.toBeInTheDocument()
  await expect.element(edit()).toBeVisible()
  await expect.element(avatar()).toHaveFocus()
  await expect.element(avatar().getByText('😎', { exact: true })).toBeVisible()
  await expect.element(card().getByText('😀', { exact: true })).toBeVisible()
  await edit().getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect.element(edit()).not.toBeInTheDocument()
  await expect.element(card().getByText('😀', { exact: true })).toBeVisible()
  await openEdit()
  await expect.element(avatar().getByText('😀', { exact: true })).toBeVisible()
  await avatar().click()
  await chooseCoolGreen()
  await picker().getByRole('button', { name: 'OK', exact: true }).click()
  await expect.element(picker()).not.toBeInTheDocument()
  await edit().getByRole('button', { name: 'Save', exact: true }).click()
  await expect.element(edit()).not.toBeInTheDocument()
  await expect.element(card().getByText('😎', { exact: true })).toBeVisible()
  expect(info()).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: asset.id },
    body: { expected_revision: 1, changes: { icon: '😎', icon_background: '#F3FEE7' } },
  })
  await openEdit()
  await avatar().click()
  await expect.element(picker().getByRole('radio', { name: 'Green', exact: true })).toBeChecked()
  await userEvent.keyboard('{Escape}')
  await expect.element(picker()).not.toBeInTheDocument()
  await edit().getByRole('button', { name: 'Cancel', exact: true }).click()
  expect(uploadImage()).not.toHaveBeenCalled()
})

it('disables Save when the original icon and background are restored', async () => {
  await setup()
  await openEdit()
  const save = edit().getByRole('button', { name: 'Save', exact: true })
  await expect.element(save).toBeDisabled()

  await avatar().click()
  await chooseCoolGreen()
  await picker().getByRole('button', { name: 'OK', exact: true }).click()
  await expect.element(save).toBeEnabled()

  await avatar().click()
  await picker()
    .getByRole('combobox', { name: 'Search emoji...', exact: true })
    .fill('Grinning face')
  await picker().getByRole('gridcell', { name: 'Grinning face', exact: true }).click()
  await picker().getByRole('radio', { name: 'Red', exact: true }).click()
  await picker().getByRole('button', { name: 'OK', exact: true }).click()
  await expect.element(save).toBeDisabled()
  expect(info()).not.toHaveBeenCalled()
})

it('saves an image file ID and displays the server icon URL after saving and reloading', async () => {
  const rendered = await setup()
  await openEdit()
  await avatar().click()
  await picker().getByRole('tab', { name: 'Image', exact: true }).click()
  const file = createGifFile('external-agent.gif')
  const savedUrl = URL.createObjectURL(file)
  const refreshedUrl = URL.createObjectURL(file)
  onTestFinished(() => {
    URL.revokeObjectURL(savedUrl)
    URL.revokeObjectURL(refreshedUrl)
  })
  info().mockImplementationOnce(({ body }) => {
    asset = {
      ...asset,
      ...body.changes,
      metadata_revision: asset.metadata_revision + 1,
      icon_url: savedUrl,
    }
    return asset
  })
  await selectImageFile(file, picker())
  const preview = picker().getByRole('img', { name: 'Image', exact: true })
  await expect.element(preview).toBeVisible()
  await expect.poll(() => (preview.element() as HTMLImageElement).naturalWidth).toBe(1)
  expect(uploadImage()).not.toHaveBeenCalled()
  await picker().getByRole('button', { name: 'OK', exact: true }).click()
  await expect.element(picker()).not.toBeInTheDocument()
  await expect.element(edit()).toBeVisible()
  await expect.element(avatar()).toHaveFocus()
  await expect.poll(() => avatar().element().querySelector('img')?.naturalWidth).toBe(1)
  await expect.element(card().getByText('😀', { exact: true })).toBeVisible()
  expect(card().element().querySelector('img')).toBeNull()
  expect(uploadImage()).toHaveBeenCalledTimes(1)
  const uploaded = uploadImage().mock.lastCall![0].body.file
  if (!(uploaded instanceof File))
    throw new TypeError('Expected the uploaded icon to remain a File')
  expect(uploaded.name).toBe(file.name)
  expect(new Uint8Array(await uploaded.arrayBuffer())).toEqual(
    new Uint8Array(await file.arrayBuffer()),
  )
  await edit().getByRole('button', { name: 'Save', exact: true }).click()
  await expect.element(edit()).not.toBeInTheDocument()
  expect(info()).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: asset.id },
    body: {
      expected_revision: 1,
      changes: { icon_type: 'image', icon: uploadedIconId, icon_background: null },
    },
  })
  await expect.poll(() => card().element().querySelector('img')?.naturalWidth).toBe(1)
  expect(card().element().querySelector('img')?.getAttribute('src')).toBe(savedUrl)
  await rendered.unmount()
  asset = { ...asset, icon_url: refreshedUrl }
  await setup()
  await expect.poll(() => card().element().querySelector('img')?.naturalWidth).toBe(1)
  expect(card().element().querySelector('img')?.getAttribute('src')).toBe(refreshedUrl)
  await openEdit()
  await expect.poll(() => avatar().element().querySelector('img')?.naturalWidth).toBe(1)
  expect(avatar().element().querySelector('img')?.getAttribute('src')).toBe(refreshedUrl)
  await edit().getByRole('button', { name: 'Cancel', exact: true }).click()
})
