import { onlineManager, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { hold, networkError, route, setupFakeApi } from '@/test/fake-api'
import { defaultIcon } from '@/test/icon-picker'
import { basePath } from '@/utils/var'
import { recommendedEmojis } from '../emoji-styles'
import { IconPickerDialog } from './harness'

const catalogPath = `${basePath}/emoji/emojibase-17.0.0/en`
const fake = setupFakeApi({
  routes: [
    route('GET', 'origin', `${catalogPath}/data.json`, () =>
      recommendedEmojis.map((emoji) => ({ emoji, label: emoji, group: 0, version: 1 })),
    ),
    route('GET', 'origin', `${catalogPath}/messages.json`, () => ({
      groups: [{ key: 'smileys', message: 'smileys', order: 0 }],
      subgroups: [],
    })),
  ],
})

const trigger = page.getByRole('button', { name: 'Choose' })
const grid = page.getByRole('grid', { name: 'app.iconPicker.emoji' })

async function renderPicker() {
  const client = new QueryClient()
  onTestFinished(() => client.clear())
  await render(
    <QueryClientProvider client={client}>
      <IconPickerDialog aria-label="Choose" value={defaultIcon} onConfirm={vi.fn()} />
    </QueryClientProvider>,
  )
}

it('requests the emoji catalog when the pointer rests on the trigger', async () => {
  const catalog = hold(fake.route('GET', 'origin', `${catalogPath}/data.json`))
  await renderPicker()

  await trigger.hover()
  await catalog.arrived
  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()

  catalog.release()
  await trigger.click()
  await expect.element(grid.getByRole('gridcell').first()).toBeVisible()
  expect(fake.route('GET', 'origin', `${catalogPath}/data.json`)).toHaveBeenCalledOnce()
})

it('requests the emoji catalog when keyboard focus rests on the trigger', async () => {
  const catalog = hold(fake.route('GET', 'origin', `${catalogPath}/data.json`))
  await renderPicker()

  await userEvent.tab()
  await expect.element(trigger).toHaveFocus()
  await catalog.arrived
  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
  catalog.release()
})

it('offers a retry while the browser is offline', async () => {
  const onLine = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
  onTestFinished(() => {
    onLine.mockRestore()
    onlineManager.setOnline(true)
  })
  fake.route('GET', 'origin', `${catalogPath}/data.json`).mockRejectedValueOnce(networkError())
  await renderPicker()
  onlineManager.setOnline(false)

  await trigger.click()
  const retry = page.getByRole('button', { name: 'common.errorBoundary.tryAgain' })
  await expect.element(retry).toBeVisible()

  await retry.click()
  await expect.element(grid.getByRole('gridcell').first()).toBeVisible()
})

it('keeps the sections in place when the emoji catalog arrives', async () => {
  localStorage.setItem(
    'dify-icon-picker-recent-emojis',
    JSON.stringify(recommendedEmojis.slice(0, 2)),
  )
  onTestFinished(() => localStorage.removeItem('dify-icon-picker-recent-emojis'))
  const catalog = hold(fake.route('GET', 'origin', `${catalogPath}/data.json`))
  await renderPicker()

  await trigger.click()
  await catalog.arrived
  const recommended = grid.getByText('app.iconPicker.recommend')
  await expect.element(recommended).toBeVisible()
  await expect.element(page.getByText('common.loading')).toHaveAttribute('role', 'status')
  expect(grid.getByRole('gridcell').all()).toHaveLength(0)
  const top = (element: Element) => element.getBoundingClientRect().top
  const before = [
    top(recommended.element()),
    top(recommended.element().parentElement!.nextElementSibling!),
  ]

  catalog.release()
  await expect.element(grid.getByRole('gridcell').first()).toBeVisible()
  const category = grid.getByText('Smileys')
  await expect.element(category).toBeInTheDocument()
  expect([top(recommended.element()), top(category.element())]).toEqual(before)
})

it('keeps the scroll position when the emoji catalog arrives', async () => {
  const catalog = hold(fake.route('GET', 'origin', `${catalogPath}/data.json`))
  await renderPicker()

  await trigger.click()
  await catalog.arrived
  await expect.element(grid.getByText('app.iconPicker.recommend')).toBeVisible()
  grid.element().scrollTo({ top: 40 })
  expect(grid.element().scrollTop).toBe(40)

  catalog.release()
  await expect.element(grid.getByRole('gridcell').first()).toBeInTheDocument()
  expect(grid.element().scrollTop).toBe(40)
})
