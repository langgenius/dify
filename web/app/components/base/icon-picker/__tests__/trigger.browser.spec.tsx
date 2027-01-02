import type { EmojiIcon, IconPickerTriggerShape, IconPickerTriggerSize } from '..'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import AppIcon from '@/app/components/base/app-icon'
import { installFakeApi } from '@/test/fake-api'
import { IconPicker, IconPickerContent, IconPickerTrigger } from '..'
import { emojiCatalogOptions } from '../emoji-data'

beforeEach(() => onTestFinished(installFakeApi({})))

const initial: EmojiIcon = { type: 'emoji', icon: '😀', background: '#FEF3F2' }

function createClient() {
  const client = new QueryClient()
  client.setQueryData(emojiCatalogOptions.queryKey, [
    {
      id: 'faces',
      label: 'Faces',
      items: [{ emoji: '😎', label: 'Cool face', version: 1 }],
    },
  ])
  return client
}

function findCornerBadge(trigger: HTMLElement) {
  return Array.from(trigger.children).find(
    (child): child is HTMLElement =>
      child instanceof HTMLElement &&
      child.getAttribute('aria-hidden') === 'true' &&
      getComputedStyle(child).position === 'absolute',
  )
}

it('renders the committed icon and corner edit badge by default, shows keyboard focus, and opens the picker', async () => {
  const client = createClient()
  await render(
    <QueryClientProvider client={client}>
      <div className="p-6">
        <IconPicker value={initial} onValueChange={vi.fn()}>
          <IconPickerTrigger aria-label="Choose icon" />
          <IconPickerContent enableImageUpload={false} />
        </IconPicker>
      </div>
    </QueryClientProvider>,
  )

  const trigger = page.getByRole('button', { name: 'Choose icon', exact: true })
  await expect.element(trigger).toBeVisible()
  await expect.element(trigger).toHaveTextContent('😀')

  const triggerEl = trigger.element() as HTMLElement
  expect(getComputedStyle(triggerEl).overflow).toBe('visible')

  const badge = findCornerBadge(triggerEl)
  expect(badge).toBeDefined()
  const triggerRect = triggerEl.getBoundingClientRect()
  const badgeRect = badge!.getBoundingClientRect()
  expect(badgeRect.width).toBeGreaterThan(0)
  expect(badgeRect.height).toBeGreaterThan(0)
  expect(badgeRect.right).toBeGreaterThanOrEqual(triggerRect.right)
  expect(badgeRect.bottom).toBeGreaterThanOrEqual(triggerRect.bottom)

  await userEvent.tab()
  await expect.element(trigger).toHaveFocus()
  expect(getComputedStyle(triggerEl).outlineStyle).toBe('solid')
  expect(Number.parseFloat(getComputedStyle(triggerEl).outlineWidth)).toBeGreaterThan(0)

  await trigger.click()
  await expect.element(page.getByRole('dialog', { name: 'app.iconPicker.title' })).toBeVisible()
  client.clear()
})

it('hides the corner edit badge and prevents opening when disabled', async () => {
  const client = createClient()
  await render(
    <QueryClientProvider client={client}>
      <div className="p-6">
        <IconPicker value={initial} onValueChange={vi.fn()}>
          <IconPickerTrigger disabled aria-label="Disabled icon trigger" />
          <IconPickerContent enableImageUpload={false} />
        </IconPicker>
      </div>
    </QueryClientProvider>,
  )

  const trigger = page.getByRole('button', { name: 'Disabled icon trigger', exact: true })
  await expect.element(trigger).toBeDisabled()
  expect(findCornerBadge(trigger.element() as HTMLElement)).toBeUndefined()

  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
  client.clear()
})

it('preserves custom children while rendering the corner edit badge and opening the picker', async () => {
  const client = createClient()
  await render(
    <QueryClientProvider client={client}>
      <div className="p-6">
        <IconPicker value={initial} onValueChange={vi.fn()}>
          <IconPickerTrigger size="3xl" shape="circle" aria-label="Change external agent icon">
            <AppIcon
              icon={null}
              size="xxl"
              shape="circle"
              className="size-16"
              fallback={{ content: '🔗', background: '#EEF4FF' }}
            />
          </IconPickerTrigger>
          <IconPickerContent enableImageUpload={false} />
        </IconPicker>
      </div>
    </QueryClientProvider>,
  )

  const trigger = page.getByRole('button', { name: 'Change external agent icon', exact: true })
  await expect.element(trigger).toBeVisible()
  await expect.element(trigger).toHaveTextContent('🔗')

  const badge = findCornerBadge(trigger.element() as HTMLElement)
  expect(badge).toBeDefined()
  expect(badge!.getBoundingClientRect().width).toBe(22)

  await trigger.click()
  await expect.element(page.getByRole('dialog', { name: 'app.iconPicker.title' })).toBeVisible()
  client.clear()
})

const sizeCases: Array<{
  size: IconPickerTriggerSize
  shape: IconPickerTriggerShape
  expectedSize: number
  expectedBadgeSize: number
}> = [
  { size: 'md', shape: 'square', expectedSize: 32, expectedBadgeSize: 16 },
  { size: 'lg', shape: 'square', expectedSize: 36, expectedBadgeSize: 16 },
  { size: 'xl', shape: 'square', expectedSize: 40, expectedBadgeSize: 18 },
  { size: '2xl', shape: 'square', expectedSize: 56, expectedBadgeSize: 22 },
  { size: '3xl', shape: 'square', expectedSize: 64, expectedBadgeSize: 22 },
  { size: '3xl', shape: 'circle', expectedSize: 64, expectedBadgeSize: 22 },
]

it('renders every T-shirt size and shape at its expected dimensions without clipping the badge', async () => {
  const client = createClient()
  await render(
    <QueryClientProvider client={client}>
      <div className="flex flex-wrap items-center gap-6 p-6">
        {sizeCases.map(({ size, shape }) => (
          <IconPicker key={`${size}-${shape}`} value={initial} onValueChange={vi.fn()}>
            <IconPickerTrigger size={size} shape={shape} aria-label={`Trigger ${size} ${shape}`} />
            <IconPickerContent enableImageUpload={false} />
          </IconPicker>
        ))}
      </div>
    </QueryClientProvider>,
  )

  for (const { size, shape, expectedSize, expectedBadgeSize } of sizeCases) {
    const trigger = page.getByRole('button', { name: `Trigger ${size} ${shape}`, exact: true })
    await expect.element(trigger).toBeVisible()
    const el = trigger.element() as HTMLElement
    const rect = el.getBoundingClientRect()
    expect(rect.width).toBe(expectedSize)
    expect(rect.height).toBe(expectedSize)

    const style = getComputedStyle(el)
    expect(style.overflow).toBe('visible')
    const radius = Number.parseFloat(style.borderTopLeftRadius)
    expect(radius >= expectedSize / 2).toBe(shape === 'circle')

    const badge = findCornerBadge(el)
    expect(badge).toBeDefined()
    const badgeRect = badge!.getBoundingClientRect()
    expect(badgeRect.width).toBe(expectedBadgeSize)
    expect(badgeRect.height).toBe(expectedBadgeSize)
  }

  client.clear()
})
