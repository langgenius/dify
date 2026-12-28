import { useLocale } from '#i18n'

// Each locale uses one Cloud revision for the document, research run and citation.
// The citation index is independent of the document's
// chunk number (zh [3] → C-3, ja [1] → C-3, en [3] → C-5).
// Coordinates use the same 850-unit browser width as the Cloud captures. Upload positions
// are relative to the top of the 628px-wide creation options capture (choose.webp).
const recordings = {
  zh: {
    uploadRow: { top: 194, height: 64 },
    dropY: 270,
    submitX: 526,
    countY: 303,
    scrollDistance: 529,
    passageY: 226,
    citationScroll: 0,
    researchX: 292,
    runX: 439,
    collapseX: 612,
    analysisY: 260,
    marker: [618, 266],
    open: [787, 282],
  },
  ja: {
    uploadRow: { top: 222, height: 76 },
    dropY: 312,
    submitX: 488,
    countY: 324,
    scrollDistance: 678,
    passageY: 212,
    citationScroll: 133,
    researchX: 287,
    runX: 447,
    collapseX: 581,
    analysisY: 271,
    marker: [585, 310],
    open: [795, 333],
  },
  en: {
    uploadRow: { top: 206, height: 76 },
    dropY: 296,
    submitX: 475,
    countY: 324,
    scrollDistance: 938,
    passageY: 236,
    citationScroll: 0,
    researchX: 286,
    runX: 449,
    collapseX: 608,
    analysisY: 282,
    marker: [740, 296],
    open: [793, 333],
  },
} as const

type Capture =
  | 'form'
  | 'choose'
  | 'upload'
  | 'contents'
  | 'selection'
  | 'segments'
  | 'research'
  | 'log'
  | 'answer'
  | 'citation'

const urls = import.meta.glob<string>('./assets/*/*.{webp,jpg}', {
  eager: true,
  query: '?url',
  import: 'default',
})

export function useGuideRecording() {
  const locale = useLocale()
  const language =
    locale === 'zh-Hans' || locale === 'zh-Hant' ? 'zh' : locale === 'ja-JP' ? 'ja' : 'en'
  return {
    language,
    ...recordings[language],
    image: (name: Capture) => {
      const ext = name === 'form' || name === 'research' || name === 'log' ? 'jpg' : 'webp'
      return urls[`./assets/${language}/${name}.${ext}`]
    },
  }
}

export type Recording = ReturnType<typeof useGuideRecording>
