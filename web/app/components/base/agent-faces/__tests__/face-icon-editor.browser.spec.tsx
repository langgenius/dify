import type { EmojiIcon, IconPickerValue } from '@/app/components/base/icon-picker'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import AppIcon from '@/app/components/base/app-icon'
import { IconPicker, IconPickerContent, IconPickerTrigger } from '@/app/components/base/icon-picker'
import { emojiCatalogOptions } from '@/app/components/base/icon-picker/emoji-data'
import { installFakeApi } from '@/test/fake-api'
import { agentFaceClassifierOptions, loadAgentFaceClassifier } from '../classifier'
import { formatAgentFaceIcon, getAgentFaces, parseAgentFaceId } from '../faces'
import { FACE_PALETTES } from '../palette'
import { getCuratedAgentFaces } from '../selection'
import { matchAgentFaceCandidates } from '../semantic-match'

beforeEach(() => onTestFinished(installFakeApi({})))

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
  seedText,
}: {
  initialValue: EmojiIcon
  enableAgentFaces?: boolean
  seedText?: { name?: string; role?: string; description?: string }
}) {
  const [value, setValue] = useState<IconPickerValue>(initialValue)
  return (
    <>
      <IconPicker enableAgentFaces={enableAgentFaces} value={value} onValueChange={setValue}>
        <IconPickerTrigger size="3xl" shape="circle" aria-label="Change agent icon" />
        <IconPickerContent
          enableImageUpload={false}
          getSeedText={seedText ? () => seedText : undefined}
        />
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

it('surfaces matched faces silently in the 4x5 grid, switches 8-color palette, and commits a face icon', async () => {
  const client = createClient()
  const classifier = await loadAgentFaceClassifier()
  client.setQueryData(agentFaceClassifierOptions.queryKey, classifier)

  const seedText = {
    name: 'Study Buddy',
    description: 'A friendly tutor that explains maths step by step',
  }
  const expectedMatched = matchAgentFaceCandidates(classifier, seedText, 4)
  const initialFace = getAgentFaces()[0]!

  await render(
    <QueryClientProvider client={client}>
      <AgentFacePickerHarness
        initialValue={{
          type: 'emoji',
          icon: formatAgentFaceIcon(initialFace.id),
          background: FACE_PALETTES[0].accent,
        }}
        seedText={seedText}
      />
    </QueryClientProvider>,
  )

  await page.getByRole('button', { name: 'Change agent icon', exact: true }).click()

  // Faces tab is active by default when editing an existing face icon.
  await expect
    .element(page.getByRole('tab', { name: 'app.iconPicker.faces', exact: true }))
    .toHaveAttribute('aria-selected', 'true')

  // Gallery renders synchronously with 20 faces; Row 1 starts with the semantically matched face.
  const faceGroup = page.getByRole('radiogroup', {
    name: 'app.iconPicker.agentFace.chooseFace',
    exact: true,
  })
  await expect.element(faceGroup).toBeVisible()
  const faceRadios = faceGroup.getByRole('radio')
  await expect
    .element(faceRadios.nth(0))
    .toHaveAttribute('aria-label', expect.stringContaining('app.iconPicker.agentFace.eyes.dots'))
  await faceRadios.nth(0).click()

  // Switch dot & halftone body palette to teal (index 4, #41C4AF).
  const styleGroup = page.getByRole('radiogroup', {
    name: 'app.iconPicker.chooseStyle',
    exact: true,
  })
  await styleGroup.getByRole('radio', { name: 'app.iconPicker.color.teal', exact: true }).click()

  // Confirm commits the matched face with the selected teal accent.
  await page.getByRole('button', { name: 'app.iconPicker.ok', exact: true }).click()
  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()

  const committed = JSON.parse(
    page.getByRole('status', { name: 'Committed agent icon', exact: true }).element().textContent ??
      '{}',
  ) as EmojiIcon
  expect(committed).toEqual({
    type: 'emoji',
    icon: formatAgentFaceIcon(expectedMatched[0]!.face.id),
    background: '#41C4AF',
  })

  client.clear()
})

it('prefetches the classifier on trigger hover when enableAgentFaces is enabled and skips it when disabled', async () => {
  const enabledClient = createClient()
  const initialFace = getAgentFaces()[0]!
  const { unmount } = await render(
    <QueryClientProvider client={enabledClient}>
      <AgentFacePickerHarness
        enableAgentFaces
        initialValue={{
          type: 'emoji',
          icon: formatAgentFaceIcon(initialFace.id),
          background: FACE_PALETTES[0].accent,
        }}
      />
    </QueryClientProvider>,
  )

  expect(enabledClient.getQueryData(agentFaceClassifierOptions.queryKey)).toBeUndefined()
  await page.getByRole('button', { name: 'Change agent icon', exact: true }).hover()
  await expect
    .poll(() => enabledClient.getQueryData(agentFaceClassifierOptions.queryKey))
    .toBeDefined()
  await unmount()
  enabledClient.clear()

  const disabledClient = createClient()
  await render(
    <QueryClientProvider client={disabledClient}>
      <AgentFacePickerHarness
        enableAgentFaces={false}
        initialValue={{ type: 'emoji', icon: '🤖', background: '#FFEAD5' }}
      />
    </QueryClientProvider>,
  )

  await page.getByRole('button', { name: 'Change agent icon', exact: true }).hover()
  await new Promise((resolve) => setTimeout(resolve, 250))
  expect(disabledClient.getQueryData(agentFaceClassifierOptions.queryKey)).toBeUndefined()
  disabledClient.clear()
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
          background: FACE_PALETTES[0].accent,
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
  expect(beforeSlots[0]).toBe(formatAgentFaceIcon(offGridFace.id))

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
  expect(parseAgentFaceId(committed.icon)).toBeDefined()
  expect(committed.icon).not.toBe(formatAgentFaceIcon(initialFace.id))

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
    icon: formatAgentFaceIcon(face.id),
    icon_background: FACE_PALETTES[0].accent,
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
