import { createDialogHandle, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import common from '@/i18n/locales/en-US/common.json'
import creation from '@/i18n/locales/en-US/knowledge-create.json'
import en from '@/i18n/locales/en-US/knowledge-space.json'
import fr from '@/i18n/locales/fr-FR/knowledge-space.json'
import ja from '@/i18n/locales/ja-JP/knowledge-space.json'
import zh from '@/i18n/locales/zh-Hans/knowledge-space.json'
import zhHant from '@/i18n/locales/zh-Hant/knowledge-space.json'
import { getInitOptions } from '@/i18n/settings'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { KnowledgeGuide } from '../dialog'

// boundary: The open guide must respond to Dify's actual language changes.
vi.unmock('react-i18next')

async function openGuide() {
  const i18n = createInstance()
  await i18n.init({
    ...getInitOptions(['knowledgeSpace', 'common']),
    lng: 'en-US',
    resources: {
      'en-US': { knowledgeSpace: en, common },
      'fr-FR': { knowledgeSpace: fr },
      'zh-Hans': { knowledgeSpace: zh },
      'zh-Hant': { knowledgeSpace: zhHant },
      'ja-JP': { knowledgeSpace: ja },
    },
  })
  const handle = createDialogHandle()
  await render(
    <I18nextProvider i18n={i18n}>
      <DialogTrigger handle={handle}>{en['guide.open']}</DialogTrigger>
      <KnowledgeGuide handle={handle} />
    </I18nextProvider>,
  )
  const trigger = page.getByRole('button', { name: en['guide.open'] })
  await trigger.click()
  const dialog = page.getByRole('dialog')
  await expect.element(dialog).toHaveAccessibleName(en['guide.open'])
  return { dialog, trigger, i18n }
}

// spec: knowledge-spaces/reopen-the-guide-from-the-agent-list
it('returns focus on dismissal and reopens at the recorded creation form', async () => {
  const { dialog, trigger } = await openGuide()
  const answer = dialog.getByRole('button', { name: en['guide.answer'] })
  await answer.click()
  await expect.element(answer).toHaveAttribute('aria-pressed', 'true')
  await expect.element(dialog.getByText(en['guide.answerHint'])).toBeVisible()
  await expect.element(dialog.getByRole('link')).not.toBeInTheDocument()
  await expect
    .element(dialog.getByRole('button', { name: creation.createTitle }))
    .not.toBeInTheDocument()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()

  await trigger.click()
  await expect
    .element(dialog.getByRole('button', { name: en['guide.create'] }))
    .toHaveAttribute('aria-pressed', 'true')
  await expect.element(dialog.getByText(en['guide.createHint'])).toBeVisible()
  await dialog.getByRole('button', { name: common['operation.close'] }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
})

// spec: knowledge-spaces/explore-the-guide-without-changing-the-workspace
it('reveals chapter progress and labels on player hover or keyboard focus', async () => {
  await page.viewport(1100, 800)
  await emulateReducedMotion(false)
  const { dialog } = await openGuide()
  const title = dialog.getByRole('heading', { name: en['guide.open'] })
  const chapter = dialog.getByRole('button', { name: en['guide.create'] })
  await expect.element(chapter).toBeInTheDocument()
  const chapterOpacity = () => getComputedStyle(chapter.element().parentElement!).opacity

  await title.hover()
  await expect.poll(chapterOpacity).toBe('0')
  await dialog.getByRole('button', { name: common['operation.pause'] }).hover()
  await expect.poll(chapterOpacity).toBe('1')
  await title.hover()
  await expect.poll(chapterOpacity).toBe('0')

  await userEvent.keyboard('{Tab}{Tab}')
  await expect.element(chapter).toHaveFocus()
  await expect.poll(chapterOpacity).toBe('1')
})

// spec: knowledge-spaces/match-guide-captures-to-the-interface-language
it('restarts with the matching recording and source citation when the interface language changes', async () => {
  const { i18n, dialog } = await openGuide()

  for (const [locale, messages, folder, citation] of [
    ['en-US', en, 'en', 3],
    ['fr-FR', fr, 'en', 3],
    ['zh-Hans', zh, 'zh', 3],
    ['ja-JP', ja, 'ja', 1],
    ['zh-Hant', zhHant, 'zh', 3],
  ] as const) {
    await i18n.changeLanguage(locale)
    await expect.element(dialog).toHaveAccessibleName(messages['guide.open'])
    await expect
      .element(dialog.getByRole('button', { name: messages['guide.create'] }))
      .toHaveAttribute('aria-pressed', 'true')
    await expect.element(dialog.getByText(messages['guide.createHint'])).toBeVisible()

    await dialog.getByRole('button', { name: messages['guide.overview'] }).click()
    await expect.element(dialog.getByText(messages['guide.overviewHint'])).toBeVisible()
    await dialog.getByRole('button', { name: messages['guide.segments'] }).click()
    await expect.element(dialog.getByText(messages['guide.segmentsHint'])).toBeVisible()
    const article = () =>
      dialog
        .getByAltText('')
        .all()
        .map((frame) => frame.element() as HTMLImageElement)
        .find((image) => image.src.includes('/contents.webp'))!
    const section = article()
    const position = section.style.translate
    expect(section).toBeVisible()
    expect(position).toContain('-')
    await dialog.getByRole('button', { name: messages['guide.answer'] }).click()
    expect(section).not.toBeVisible()
    // Camera close-ups need at least three source pixels per unscaled stage pixel.
    await expect
      .poll(() =>
        dialog
          .getByAltText('')
          .all()
          .map((frame) => frame.element() as HTMLImageElement)
          .filter(
            (image) =>
              image.src.includes(`/assets/${folder}/`) &&
              image.naturalWidth >= 3 * image.offsetWidth &&
              image.offsetWidth > 0,
          )
          .map((image) => image.src.split('/').pop()?.split('?')[0]),
      )
      .toEqual(
        expect.arrayContaining([
          'create.webp',
          'choose.webp',
          'upload.webp',
          'overview.webp',
          'documents.webp',
          'contents.webp',
          'selection.webp',
          'flow.webp',
          'filters.webp',
          'segments.webp',
          'answer.webp',
          'citation.webp',
          'log.webp',
          'quick.webp',
          'research.webp',
        ]),
      )
    await dialog.getByRole('button', { name: messages['guide.source'] }).click()
    const hint = messages['guide.sourceHint'].replace('{{citation}}', String(citation))
    await expect.element(dialog.getByText(hint)).toBeVisible()
    // Following a citation must return to the same illustrated section, even when
    // the result rank differs from the chunk number in the source document.
    expect(article()).toBeVisible()
    expect(article().src).toBe(section.src)
    expect(article().style.translate).toBe(position)
  }
})
