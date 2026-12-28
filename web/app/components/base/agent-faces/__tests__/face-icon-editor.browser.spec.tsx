import type { EmojiIcon, IconPickerValue } from '@/app/components/base/icon-picker'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import AppIcon from '@/app/components/base/app-icon'
import { IconPicker, IconPickerContent, IconPickerTrigger } from '@/app/components/base/icon-picker'
import { emojiCatalogOptions } from '@/app/components/base/icon-picker/emoji-data'
import { installFakeApi } from '@/test/fake-api'
import { formatAgentFaceIcon, getAgentFaces, parseAgentFaceIcon } from '../faces'
import { DEFAULT_FACE_SURFACE, FACE_PALETTES } from '../palette'
import { getCuratedAgentFaces } from '../selection'

beforeEach(() => {
  localStorage.removeItem('dify-icon-picker-recent-emojis')
  onTestFinished(installFakeApi({}))
})

function createClient() {
  const client = new QueryClient()
  client.setQueryData(emojiCatalogOptions.queryKey, [
    {
      id: 'faces',
      label: 'Faces',
      items: [{ emoji: '🤖', label: 'Robot', version: 1 }],
    },
  ])
  return client
}

function AgentFacePickerHarness({
  initialValue,
  enableAgentFaces = true,
}: {
  initialValue: EmojiIcon
  enableAgentFaces?: boolean
}) {
  const [value, setValue] = useState<IconPickerValue>(initialValue)
  return (
    <>
      <IconPicker value={value} onValueChange={setValue}>
        <IconPickerTrigger size="3xl" shape="circle" aria-label="Change agent icon" />
        <IconPickerContent enableImageUpload={false} enableAgentFaces={enableAgentFaces} />
      </IconPicker>
      <output aria-label="Committed agent icon">{JSON.stringify(value)}</output>
    </>
  )
}

function readFaceSlotValues(group: Element) {
  return Array.from(group.querySelectorAll<HTMLInputElement>('input[type="radio"]')).map(
    (input) => input.value,
  )
}

const faceTiles = page
  .getByRole('radiogroup', { name: 'app.iconPicker.agentFace.chooseFace', exact: true })
  .getByRole('radio')
const colorGroup = page.getByRole('radiogroup', {
  name: 'app.iconPicker.agentFace.color',
  exact: true,
})
const surfaceGroup = page.getByRole('radiogroup', {
  name: 'app.iconPicker.agentFace.background',
  exact: true,
})
const color = (name: string) =>
  colorGroup.getByRole('radio', { name: `app.iconPicker.color.${name}`, exact: true })
const surface = (name: string) =>
  surfaceGroup.getByRole('radio', {
    name: `app.iconPicker.agentFace.surface.${name}`,
    exact: true,
  })
const committedIcon = page.getByRole('status', { name: 'Committed agent icon', exact: true })
const confirm = page.getByRole('button', { name: 'app.iconPicker.ok', exact: true })

async function openPicker(initialValue: EmojiIcon) {
  const client = createClient()
  onTestFinished(() => client.clear())
  await render(
    <QueryClientProvider client={client}>
      <AgentFacePickerHarness initialValue={initialValue} />
    </QueryClientProvider>,
  )
  await page.getByRole('button', { name: 'Change agent icon', exact: true }).click()
}

it('keeps the color and gray surface set on a face after comparing it with another one', async () => {
  const face = getCuratedAgentFaces()[1]!
  await openPicker({
    type: 'emoji',
    icon: formatAgentFaceIcon(face.id, 'orange'),
    background: DEFAULT_FACE_SURFACE.light,
  })
  await expect.element(faceTiles.nth(1)).toBeChecked()
  await expect.element(surface('warmGray')).toBeChecked()

  await color('teal').click()
  await surface('coolGreenGray').click()
  await expect.element(surface('coolGreenGray')).toBeChecked()

  await faceTiles.nth(5).click()
  await expect.element(color('teal')).not.toBeChecked()
  await expect.element(surface('warmGray')).toBeChecked()

  await faceTiles.nth(1).click()
  await expect.element(color('teal')).toBeChecked()
  await expect.element(surface('coolGreenGray')).toBeChecked()

  await confirm.click()
  await expect.element(committedIcon).toHaveTextContent(
    JSON.stringify({
      type: 'emoji',
      icon: formatAgentFaceIcon(face.id, 'teal'),
      background: '#E9F4F1',
    }),
  )

  // Reopening restores both the committed accent and gray surface.
  await page.getByRole('button', { name: 'Change agent icon', exact: true }).click()
  await expect.element(color('teal')).toBeChecked()
  await expect.element(surface('coolGreenGray')).toBeChecked()
})

it('commits the default warm gray hex when switching back from a tinted surface', async () => {
  const face = getCuratedAgentFaces()[0]!
  await openPicker({
    type: 'emoji',
    icon: formatAgentFaceIcon(face.id, 'violet'),
    background: '#ECF2F9',
  })
  await expect.element(color('violet')).toBeChecked()
  await expect.element(surface('coolGray')).toBeChecked()

  await surface('warmGray').click()
  await confirm.click()
  await expect.element(committedIcon).toHaveTextContent(
    JSON.stringify({
      type: 'emoji',
      icon: formatAgentFaceIcon(face.id, 'violet'),
      background: '#F4F1EA',
    }),
  )
})

it('aligns the five gray surface circles with the first five color circles and keeps the 4x5 gallery scroll-free', async () => {
  await page.viewport(1280, 900)
  const face = getCuratedAgentFaces()[0]!
  await openPicker({ type: 'emoji', icon: formatAgentFaceIcon(face.id), background: '#B498FF' })
  await expect.element(colorGroup).toBeVisible()
  await expect.element(surfaceGroup).toBeVisible()

  const colorRadios = Array.from(colorGroup.element().querySelectorAll('[role="radio"]'))
  const surfaceRadios = Array.from(surfaceGroup.element().querySelectorAll('[role="radio"]'))
  expect(colorRadios).toHaveLength(8)
  expect(surfaceRadios).toHaveLength(5)

  for (let i = 0; i < surfaceRadios.length; i++) {
    const colorRect = colorRadios[i]!.getBoundingClientRect()
    const surfaceRect = surfaceRadios[i]!.getBoundingClientRect()
    const colorCenterX = colorRect.left + colorRect.width / 2
    const surfaceCenterX = surfaceRect.left + surfaceRect.width / 2
    expect(Math.abs(surfaceCenterX - colorCenterX)).toBeLessThanOrEqual(0.5)
  }

  const galleryScroller = faceTiles.nth(0).element().closest('[role="radiogroup"]')?.parentElement
  expect(galleryScroller).not.toBeNull()
  expect(galleryScroller!.scrollHeight).toBeLessThanOrEqual(galleryScroller!.clientHeight)
})

it('supports keyboard arrow selection across the gray surface radio group', async () => {
  const face = getCuratedAgentFaces()[0]!
  await openPicker({ type: 'emoji', icon: formatAgentFaceIcon(face.id), background: '#B498FF' })
  await surface('warmGray').click()
  await expect.element(surface('warmGray')).toBeChecked()

  await userEvent.keyboard('{ArrowRight}')
  await expect.element(surface('neutralGray')).toBeChecked()

  await userEvent.keyboard('{ArrowRight}')
  await expect.element(surface('coolGray')).toBeChecked()
})

it('replaces an emoji with a face', async () => {
  await openPicker({ type: 'emoji', icon: '🧸', background: '#F5F3FF' })
  await page.getByRole('tab', { name: 'app.iconPicker.faces', exact: true }).click()
  await faceTiles.nth(3).click()
  await confirm.click()
  await expect
    .element(committedIcon)
    .toMatchTextContent(`"icon":"${formatAgentFaceIcon(getCuratedAgentFaces()[3]!.id)}"`)
})

it('replaces a face with an emoji', async () => {
  await openPicker({
    type: 'emoji',
    icon: formatAgentFaceIcon(getCuratedAgentFaces()[0]!.id),
    background: '#F37200',
  })
  await page.getByRole('tab', { name: 'app.iconPicker.emoji', exact: true }).click()
  await expect.element(confirm).toBeDisabled()
  await page.getByRole('gridcell', { name: 'Robot', exact: true }).click()
  await confirm.click()
  await expect.element(committedIcon).toMatchTextContent('"icon":"🤖"')
})

it('shows the shuffled face selected in the gallery', async () => {
  await openPicker({
    type: 'emoji',
    icon: formatAgentFaceIcon(getCuratedAgentFaces()[0]!.id),
    background: '#F37200',
  })
  await expect.element(faceTiles.nth(0)).toBeChecked()
  const random = vi.spyOn(Math, 'random').mockReturnValue(0.99)
  onTestFinished(() => random.mockRestore())

  await page.getByRole('button', { name: 'app.iconPicker.tryYourLuck', exact: true }).click()
  await expect.element(faceTiles.nth(0)).toBeChecked()
  const group = faceTiles.nth(0).element().closest('[role="radiogroup"]')!
  const shuffledFaceId = readFaceSlotValues(group)[0]!
  expect(getCuratedAgentFaces().map((face) => face.id)).not.toContain(shuffledFaceId)

  await confirm.click()
  const committed = JSON.parse(committedIcon.element().textContent ?? '{}') as EmojiIcon
  expect(parseAgentFaceIcon(committed.icon)?.face.id).toBe(shuffledFaceId)
  expect(committed.background).toMatch(/^#[0-9A-F]{6}$/)
})

it('keeps all 20 gallery slots stationary when selecting another face after opening with an off-grid face', async () => {
  const client = createClient()
  const curatedIds = new Set(getCuratedAgentFaces().map((face) => face.id))
  const offGridFace = getAgentFaces().find((face) => !curatedIds.has(face.id))!

  await render(
    <QueryClientProvider client={client}>
      <AgentFacePickerHarness
        initialValue={{
          type: 'emoji',
          icon: formatAgentFaceIcon(offGridFace.id),
          background: DEFAULT_FACE_SURFACE.light,
        }}
      />
    </QueryClientProvider>,
  )

  await page.getByRole('button', { name: 'Change agent icon', exact: true }).click()
  const faceGroup = page.getByRole('radiogroup', {
    name: 'app.iconPicker.agentFace.chooseFace',
    exact: true,
  })
  await expect.element(faceGroup).toBeVisible()

  const beforeSlots = readFaceSlotValues(faceGroup.element())
  expect(beforeSlots).toHaveLength(20)
  expect(beforeSlots[0]).toBe(offGridFace.id)

  // Clicking a curated face in the grid must NOT drop the pinned slot or shift neighboring tiles.
  await faceGroup.getByRole('radio').nth(6).click()
  await expect.element(faceGroup.getByRole('radio').nth(6)).toHaveAttribute('aria-checked', 'true')
  expect(readFaceSlotValues(faceGroup.element())).toEqual(beforeSlots)

  // Clicking Try your luck updates at most the single pinned slot (index 0); slots 1..19 never shift.
  await page.getByRole('button', { name: 'app.iconPicker.tryYourLuck', exact: true }).click()
  const afterShuffleSlots = readFaceSlotValues(faceGroup.element())
  expect(afterShuffleSlots.slice(1)).toEqual(beforeSlots.slice(1))

  client.clear()
})

it('shuffles to a different face when clicking Try your luck', async () => {
  const client = createClient()
  const initialFace = getAgentFaces()[0]!

  await render(
    <QueryClientProvider client={client}>
      <AgentFacePickerHarness
        initialValue={{
          type: 'emoji',
          icon: formatAgentFaceIcon(initialFace.id),
          background: FACE_PALETTES[0].accent,
        }}
      />
    </QueryClientProvider>,
  )

  await page.getByRole('button', { name: 'Change agent icon', exact: true }).click()
  await expect
    .element(
      page.getByRole('radiogroup', {
        name: 'app.iconPicker.agentFace.chooseFace',
        exact: true,
      }),
    )
    .toBeVisible()

  await page.getByRole('button', { name: 'app.iconPicker.tryYourLuck', exact: true }).click()
  await page.getByRole('button', { name: 'app.iconPicker.ok', exact: true }).click()
  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()

  const committed = JSON.parse(
    page.getByRole('status', { name: 'Committed agent icon', exact: true }).element().textContent ??
      '{}',
  ) as EmojiIcon
  expect(committed.type).toBe('emoji')
  expect(parseAgentFaceIcon(committed.icon)?.face.id).toBeDefined()
  expect(parseAgentFaceIcon(committed.icon)?.face.id).not.toBe(initialFace.id)

  client.clear()
})

it('does not expose the Faces tab when enableAgentFaces is omitted', async () => {
  const client = createClient()
  await render(
    <QueryClientProvider client={client}>
      <AgentFacePickerHarness
        enableAgentFaces={false}
        initialValue={{ type: 'emoji', icon: '🤖', background: '#FFEAD5' }}
      />
    </QueryClientProvider>,
  )

  await page.getByRole('button', { name: 'Change agent icon', exact: true }).click()
  await expect
    .element(page.getByRole('dialog', { name: 'app.iconPicker.title', exact: true }))
    .toBeVisible()
  await expect
    .element(page.getByRole('tab', { name: 'app.iconPicker.faces', exact: true }))
    .not.toBeInTheDocument()

  client.clear()
})

it('applies optical detail simplification across full, compact, and tiny AppIcon sizes', async () => {
  const face = getAgentFaces().find((f) => f.geometry.dotsPath.length > 0)!
  const icon = {
    icon_type: 'emoji' as const,
    icon: formatAgentFaceIcon(face.id, FACE_PALETTES[0].id),
    icon_background: '#ECF2F9',
  }

  await render(
    <div className="flex items-center gap-4 p-4">
      <div data-testid="full">
        <AppIcon icon={icon} size="xxl" shape="circle" />
      </div>
      <div data-testid="compact">
        <AppIcon icon={icon} size="small" shape="circle" />
      </div>
      <div data-testid="tiny">
        <AppIcon icon={icon} size="xs" shape="circle" />
      </div>
    </div>,
  )

  const fullPaths = page.getByTestId('full').element().querySelectorAll('svg path').length
  const compactPaths = page.getByTestId('compact').element().querySelectorAll('svg path').length
  const tinyPaths = page.getByTestId('tiny').element().querySelectorAll('svg path').length

  // full renders head + body + checker dots; compact drops checker dots; tiny drops body.
  expect(fullPaths).toBeGreaterThan(compactPaths)
  expect(compactPaths).toBeGreaterThan(tinyPaths)
  expect(tinyPaths).toBeGreaterThanOrEqual(1)
})
