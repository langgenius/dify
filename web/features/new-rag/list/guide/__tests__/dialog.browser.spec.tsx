import { createDialogHandle, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { createInstance } from 'i18next'
import resourcesToBackend from 'i18next-resources-to-backend'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { loadI18nResource } from '@/i18n/load-resource'
import roster from '@/i18n/locales/en-US/agent-roster.json'
import common from '@/i18n/locales/en-US/common.json'
import en from '@/i18n/locales/en-US/knowledge-space.json'
import fr from '@/i18n/locales/fr-FR/knowledge-space.json'
import ja from '@/i18n/locales/ja-JP/knowledge-space.json'
import zh from '@/i18n/locales/zh-Hans/knowledge-space.json'
import zhHant from '@/i18n/locales/zh-Hant/knowledge-space.json'
import { getInitOptions } from '@/i18n/settings'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { createTestNavigation } from '@/test/next-navigation'
import { basePath } from '@/utils/var'
import { KnowledgeGuide } from '../dialog'

// boundary: The open guide must respond to Dify's actual language changes.
vi.unmock('react-i18next')

const dialog = () => page.getByRole('dialog')
const button = (name: string) => dialog().getByRole('button', { name })
const next = () => button(roster['external.guide.next'])
const play = () => button(common['operation.play'])
const pause = () => button(common['operation.pause'])

async function openGuide() {
  const i18n = createInstance().use(resourcesToBackend(loadI18nResource))
  await i18n.init({
    ...getInitOptions(['knowledgeSpace', 'knowledgeCreate', 'agentRoster', 'common']),
    lng: 'en-US',
    resources: {
      'en-US': { knowledgeSpace: en, agentRoster: roster, common },
      'fr-FR': { knowledgeSpace: fr },
      'zh-Hans': { knowledgeSpace: zh },
      'zh-Hant': { knowledgeSpace: zhHant },
      'ja-JP': { knowledgeSpace: ja },
    },
  })
  const { NavigationProvider } = createTestNavigation()
  const handle = createDialogHandle()
  await render(
    <NavigationProvider>
      <I18nextProvider i18n={i18n}>
        <DialogTrigger handle={handle}>{en['guide.open']}</DialogTrigger>
        <KnowledgeGuide handle={handle} canCreate />
      </I18nextProvider>
    </NavigationProvider>,
  )
  const trigger = page.getByRole('button', { name: en['guide.open'] })
  await trigger.click()
  await expect.element(dialog()).toHaveAccessibleName(en['guide.organize.title'])
  return { trigger, i18n }
}

const captures = () =>
  dialog()
    .getByAltText('')
    .all()
    .map((frame) => frame.element() as HTMLImageElement)

async function expectCaptures(folder: string, names: string[]) {
  const directory = `${basePath}/images/new-rag/guide/assets/${folder}/`
  await expect
    .poll(() =>
      captures()
        .filter((image) => image.naturalWidth > 0)
        .map((image) => new URL(image.src).pathname),
    )
    .toEqual(expect.arrayContaining(names.map((name) => directory + name)))
}

// spec: knowledge-spaces/explore-the-guide-without-changing-the-workspace
it('keeps playback paused across steps and returns focus on skip', async () => {
  await emulateReducedMotion(false)
  const { trigger } = await openGuide()
  await expect.element(next()).toHaveFocus()
  await expect.element(dialog().getByText('Step 1 of 3')).toBeVisible()
  await expect.element(dialog().getByText(en['guide.organize.description'])).toBeVisible()
  await expect.element(pause()).toBeVisible()
  await pause().click()
  await expect.element(play()).toBeVisible()

  await next().click()
  await expect.element(dialog()).toHaveAccessibleName(en['guide.add.title'])
  await expect.element(dialog().getByText('Step 2 of 3')).toBeVisible()
  await expect.element(dialog().getByText(en['guide.add.description'])).toBeVisible()
  await expect.element(play()).toBeVisible()
  await expect.element(next()).toHaveFocus()
  await button(common['operation.back']).click()
  await expect.element(dialog()).toHaveAccessibleName(en['guide.organize.title'])
  await button(common['operation.skip']).click()
  await expect.element(dialog()).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
})

// spec: knowledge-spaces/explore-the-guide-without-changing-the-workspace
// spec: knowledge-spaces/watch-the-guide-with-reduced-motion
it('shows a still demo on mobile and waits for Next even after a full playback loop', async () => {
  await page.viewport(390, 844)
  await openGuide()
  await expect.element(play()).toBeVisible()
  await expectCaptures('en', ['segments.webp'])
  vi.useFakeTimers({ toFake: ['performance', 'requestAnimationFrame', 'cancelAnimationFrame'] })
  try {
    await play().click()
    await expect.element(pause()).toBeVisible()
    // Advance beyond the longest scene without waiting for playback in real time.
    vi.advanceTimersByTime(9_000)
    await expect.element(dialog()).toHaveAccessibleName(en['guide.organize.title'])
    await pause().click()
  } finally {
    vi.useRealTimers()
  }
  await expect.element(play()).toBeVisible()
  await next().click()
  await expect.element(dialog()).toHaveAccessibleName(en['guide.add.title'])
  await expect.element(play()).toBeVisible()
})

// spec: knowledge-spaces/match-guide-captures-to-the-interface-language
// spec: knowledge-spaces/check-the-source-of-a-research-answer
it('resets on a language change and follows a citation back to the same passage', async () => {
  const { i18n } = await openGuide()
  const article = () => captures().find((image) => image.src.includes('/contents.webp'))!

  for (const [locale, messages, folder] of [
    ['en-US', en, 'en'],
    ['fr-FR', fr, 'en'],
    ['zh-Hans', zh, 'zh'],
    ['ja-JP', ja, 'ja'],
    ['zh-Hant', zhHant, 'zh'],
  ] as const) {
    await i18n.changeLanguage(locale)
    const t = i18n.getFixedT(locale, 'agentRoster')
    const advance = button(t(($) => $['external.guide.next']))
    await expect.element(dialog()).toHaveAccessibleName(messages['guide.organize.title'])
    await expectCaptures(folder, ['segments.webp', 'contents.webp'])
    expect(captures().some((image) => /\/(?:upload|log|answer|citation)\./.test(image.src))).toBe(
      false,
    )
    await expect.poll(() => article().style.translate).toContain('-')
    const original = article()
    const position = original.style.translate
    expect(original).toBeVisible()

    await advance.click()
    await expect.element(dialog()).toHaveAccessibleName(messages['guide.add.title'])
    await expectCaptures(folder, ['form.jpg', 'choose.webp', 'upload.webp'])
    expect(original).not.toBeInTheDocument()
    expect(captures().some((image) => /\/(?:log|answer|citation)\./.test(image.src))).toBe(false)

    await advance.click()
    await expect.element(dialog()).toHaveAccessibleName(messages['guide.research.title'])
    await expect.element(dialog().getByText(messages['guide.research.description'])).toBeVisible()
    await expectCaptures(folder, [
      'research.jpg',
      'log.jpg',
      'answer.webp',
      'citation.webp',
      'contents.webp',
    ])
    await expect.poll(() => article().style.translate).toBe(position)
    expect(article()).toBeVisible()
    expect(article().src).toBe(original.src)
    const step = t(($) => $['external.guide.step'], { current: 3, total: 3 })
    const create = i18n.getFixedT(locale, 'knowledgeCreate')(($) => $.createTitle)
    await expect.element(dialog().getByText(step)).toBeVisible()
    await expect.element(button(create)).toBeVisible()
  }
})
