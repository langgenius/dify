import { useLocale } from '#i18n'

// The overview is illustrative. Each document, research run and citation comes from a
// single Cloud revision per locale. The citation index is independent of the document's
// chunk number (zh [3] → C-3, ja [1] → C-3, en [3] → C-5).
// Coordinates use the same 850-unit browser width as the Cloud captures. Positions within the
// creation form refer to the 628px-wide form itself, before the camera scales it.
const recordings = {
  zh: {
    citation: 3,
    nameWidth: 127,
    descriptionWidth: 373,
    permissionY: 338,
    uploadY: 610,
    dropY: 674,
    submitX: 526,
    rowY: 140,
    countY: 303,
    scrollDistance: 529,
    flowScroll: 219,
    thumbnailY: 204,
    passageY: 226,
    chunkY: 120,
    citationScroll: 0,
    lines: [276, 272, 52],
    researchX: 292,
    runX: 439,
    collapseX: 612,
    sourcesY: 188,
    analysisY: 260,
    answerY: 210,
    answerZoom: 2.5,
    marker: [618, 266],
    open: [787, 282],
  },
  ja: {
    citation: 1,
    nameWidth: 152,
    descriptionWidth: 520,
    permissionY: 354,
    uploadY: 645,
    dropY: 714,
    submitX: 488,
    rowY: 204,
    countY: 324,
    scrollDistance: 678,
    flowScroll: 279,
    thumbnailY: 191,
    passageY: 212,
    chunkY: 92,
    citationScroll: 133,
    lines: [268, 269, 276, 88],
    researchX: 287,
    runX: 447,
    collapseX: 581,
    sourcesY: 198,
    analysisY: 271,
    answerY: 232,
    answerZoom: 2.03,
    marker: [585, 310],
    open: [795, 333],
  },
  en: {
    citation: 3,
    nameWidth: 166,
    descriptionWidth: 505,
    permissionY: 338,
    uploadY: 615,
    dropY: 687,
    submitX: 475,
    rowY: 172,
    countY: 324,
    scrollDistance: 938,
    flowScroll: 450,
    thumbnailY: 215,
    passageY: 236,
    chunkY: 92,
    citationScroll: 0,
    lines: [250, 238, 269, 106],
    researchX: 286,
    runX: 449,
    collapseX: 608,
    sourcesY: 198,
    analysisY: 282,
    answerY: 218,
    answerZoom: 2.36,
    marker: [740, 296],
    open: [793, 333],
  },
} as const

type Capture =
  | 'create'
  | 'choose'
  | 'upload'
  | 'overview'
  | 'documents'
  | 'contents'
  | 'selection'
  | 'flow'
  | 'filters'
  | 'segments'
  | 'quick'
  | 'research'
  | 'log'
  | 'answer'
  | 'citation'
const urls = import.meta.glob<string>('./assets/*/*.webp', {
  eager: true,
  query: '?url',
  import: 'default',
})

export function useGuideRecording() {
  const locale = useLocale()
  const language =
    locale === 'zh-Hans' || locale === 'zh-Hant' ? 'zh' : locale === 'ja-JP' ? 'ja' : 'en'
  return {
    locale,
    language,
    ...recordings[language],
    image: (name: Capture) => urls[`./assets/${language}/${name}.webp`],
  }
}

export type Recording = ReturnType<typeof useGuideRecording>
