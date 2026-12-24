import type { ApiKeyItem } from '@dify/contracts/api/console/apps/types.gen'
import type { ComponentProps } from 'react'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { useRef } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { ApiKeyDialogContent } from '../api-key-dialog-content'
import { ApiKeyListContent } from '../api-key-list-content'
import { maskApiKey } from '../mask-api-key'

// boundary: load real en-US copy so layout geometry measures production headers, scope labels, and timestamps.
vi.mock('react-i18next', async () => {
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  const { default: appApi } = await import('@/i18n/locales/en-US/app-api.json')
  const { default: common } = await import('@/i18n/locales/en-US/common.json')
  const { default: time } = await import('@/i18n/locales/en-US/time.json')
  return createReactI18nextMock({ ...appApi, ...common, ...time })
})

const DATASET_KEYS: ApiKeyItem[] = [
  {
    id: 'dataset-key-all',
    token: 'dataset-all-knowledge-secret-1234',
    type: 'dataset',
    created_at: 1797849045,
    last_used_at: 1798462738,
    dataset_ids: [],
    knowledge_space_ids: [],
  },
  {
    id: 'dataset-key-scoped',
    token: 'dataset-scoped-secret-5678',
    type: 'dataset',
    created_at: 1798462738,
    last_used_at: null,
    dataset_ids: Array.from({ length: 10 }, (_, index) => `dataset-${index + 1}`),
    knowledge_space_ids: [],
  },
]

const APP_KEYS: ApiKeyItem[] = [
  {
    id: 'app-key-1',
    token: 'app-secret-token-abcdef1234',
    type: 'app',
    created_at: 1797849045,
    last_used_at: 1797849045,
  },
  {
    id: 'app-key-2',
    token: 'app-secret-token-ghijkl5678',
    type: 'app',
    created_at: 1797849045,
    last_used_at: null,
  },
]

type TableOptions = Pick<
  ComponentProps<typeof ApiKeyListContent>,
  'apiKeys' | 'canManage' | 'showScope' | 'allowCopy'
>

function ApiKeyTableHarness(props: TableOptions) {
  const finalFocusRef = useRef<HTMLButtonElement>(null)
  return (
    <Dialog open>
      <ApiKeyDialogContent>
        <ApiKeyListContent
          {...props}
          isDeleting={false}
          isFetching={false}
          isError={false}
          onRetry={vi.fn()}
          onDelete={vi.fn()}
          finalFocus={finalFocusRef}
        >
          <button ref={finalFocusRef} type="button">
            Create
          </button>
        </ApiKeyListContent>
      </ApiKeyDialogContent>
    </Dialog>
  )
}

async function renderApiKeyDialog(props: TableOptions) {
  onTestFinished(guardUnexpectedFetch())
  const { wrapper: Wrapper } = createConsoleQueryWrapper()
  return render(
    <Wrapper>
      <ApiKeyTableHarness {...props} />
    </Wrapper>,
  )
}

function expectInsideHorizontally(element: HTMLElement, container: HTMLElement) {
  const rect = element.getBoundingClientRect()
  const containerRect = container.getBoundingClientRect()
  expect(rect.width).toBeGreaterThan(0)
  expect(rect.left).toBeGreaterThanOrEqual(containerRect.left)
  expect(rect.right).toBeLessThanOrEqual(containerRect.right)
}

describe('ApiKeyTable layout', () => {
  it('fits all five dataset key columns and keeps delete buttons visible inside the desktop dialog', async () => {
    await page.viewport(1280, 800)
    const screen = await renderApiKeyDialog({
      apiKeys: DATASET_KEYS,
      canManage: true,
      showScope: true,
    })

    const table = screen.getByRole('table', { name: 'API Key' })
    await expect.element(table).toBeVisible()

    const scrollContainer = table.element().parentElement!
    expect(scrollContainer.scrollWidth).toBeLessThanOrEqual(scrollContainer.clientWidth)

    for (const text of [
      maskApiKey(DATASET_KEYS[0]!.token),
      'All Knowledge Bases',
      '10 knowledge bases',
      '12/21/2026 10:30:45 AM',
      '12/28/2026 12:58:58 PM',
    ]) {
      const cell = screen.getByRole('cell', { name: text }).first()
      await expect.element(cell).toBeVisible()
      const cellEl = cell.element()
      expect(cellEl.scrollWidth).toBeLessThanOrEqual(cellEl.clientWidth)
    }

    for (const apiKey of DATASET_KEYS) {
      const deleteButton = screen.getByRole('button', {
        name: `Delete ${maskApiKey(apiKey.token)}`,
      })
      await expect.element(deleteButton).toBeVisible()
      expectInsideHorizontally(deleteButton.element() as HTMLElement, scrollContainer)
    }
  })

  it('fits app key columns with both copy and delete buttons visible without overlap', async () => {
    await page.viewport(1280, 800)
    const screen = await renderApiKeyDialog({
      apiKeys: APP_KEYS,
      canManage: true,
      showScope: false,
      allowCopy: true,
    })

    const table = screen.getByRole('table', { name: 'API Key' })
    await expect.element(table).toBeVisible()

    const scrollContainer = table.element().parentElement!
    expect(scrollContainer.scrollWidth).toBeLessThanOrEqual(scrollContainer.clientWidth)

    for (const apiKey of APP_KEYS) {
      const masked = maskApiKey(apiKey.token)
      const row = screen.getByRole('row', { name: new RegExp(masked.replaceAll('.', '\\.')) })
      const copyButton = row.getByRole('button', { name: 'Copy' })
      const deleteButton = row.getByRole('button', { name: `Delete ${masked}` })

      await expect.element(copyButton).toBeVisible()
      await expect.element(deleteButton).toBeVisible()

      const copyEl = copyButton.element() as HTMLElement
      const deleteEl = deleteButton.element() as HTMLElement
      expectInsideHorizontally(copyEl, scrollContainer)
      expectInsideHorizontally(deleteEl, scrollContainer)
      expect(copyEl.getBoundingClientRect().right).toBeLessThanOrEqual(
        deleteEl.getBoundingClientRect().left,
      )
    }
  })

  it('fits five columns together with both copy and delete buttons at desktop width', async () => {
    await page.viewport(1280, 800)
    const screen = await renderApiKeyDialog({
      apiKeys: DATASET_KEYS,
      canManage: true,
      showScope: true,
      allowCopy: true,
    })

    const table = screen.getByRole('table', { name: 'API Key' })
    await expect.element(table).toBeVisible()

    const scrollContainer = table.element().parentElement!
    expect(scrollContainer.scrollWidth).toBeLessThanOrEqual(scrollContainer.clientWidth)

    for (const text of [
      maskApiKey(DATASET_KEYS[0]!.token),
      'All Knowledge Bases',
      '10 knowledge bases',
      '12/21/2026 10:30:45 AM',
      '12/28/2026 12:58:58 PM',
    ]) {
      const cell = screen.getByRole('cell', { name: text }).first()
      await expect.element(cell).toBeVisible()
      const cellEl = cell.element()
      expect(cellEl.scrollWidth).toBeLessThanOrEqual(cellEl.clientWidth)
    }

    for (const apiKey of DATASET_KEYS) {
      const masked = maskApiKey(apiKey.token)
      const row = screen.getByRole('row', { name: new RegExp(masked.replaceAll('.', '\\.')) })
      const copyButton = row.getByRole('button', { name: 'Copy' })
      const deleteButton = row.getByRole('button', { name: `Delete ${masked}` })

      await expect.element(copyButton).toBeVisible()
      await expect.element(deleteButton).toBeVisible()

      const copyEl = copyButton.element() as HTMLElement
      const deleteEl = deleteButton.element() as HTMLElement
      expectInsideHorizontally(copyEl, scrollContainer)
      expectInsideHorizontally(deleteEl, scrollContainer)
      expect(copyEl.getBoundingClientRect().right).toBeLessThanOrEqual(
        deleteEl.getBoundingClientRect().left,
      )
    }
  })

  it('keeps the dialog within a narrow viewport while allowing the table to scroll horizontally', async () => {
    await page.viewport(375, 800)
    const screen = await renderApiKeyDialog({
      apiKeys: DATASET_KEYS,
      canManage: true,
      showScope: true,
    })

    const dialog = screen.getByRole('dialog', { name: 'API Key' })
    await expect.element(dialog).toBeVisible()
    const dialogRect = dialog.element().getBoundingClientRect()
    expect(dialogRect.left).toBeGreaterThanOrEqual(0)
    expect(dialogRect.right).toBeLessThanOrEqual(375)

    const table = screen.getByRole('table', { name: 'API Key' })
    await expect.element(table).toBeVisible()
    const scrollContainer = table.element().parentElement!
    expect(scrollContainer.scrollWidth).toBeGreaterThan(scrollContainer.clientWidth)

    const deleteButton = screen.getByRole('button', {
      name: `Delete ${maskApiKey(DATASET_KEYS[0]!.token)}`,
    })
    await deleteButton.click()
    await expect
      .element(screen.getByRole('alertdialog', { name: 'Delete this secret key?' }))
      .toBeVisible()
  })
})
