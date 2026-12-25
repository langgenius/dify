import type { Recording } from './captures'
import type { SceneScript, SceneShot } from '@/app/components/base/quick-guide/scene-context'

export const progress = (elapsed: number, duration: number) =>
  Math.min(1, Math.max(0, elapsed / duration))

export const beats = {
  start: 0,
  mode: 2.86,
  pick: 3.64,
  files: 3.86,
  submit: 6.03,
  list: 6.32,
  overview: 7.5,
  documents: 14.65,
  detail: 17.15,
  flow: 19.52,
  closeFlow: 21.54,
  section: 22.78,
  filters: 25.85,
  closeFilters: 28.62,
  ask: 32.95,
  research: 37.65,
  run: 39.15,
  sources: 41.7,
  analysis: 44,
  collapse: 48.05,
  cite: 54.65,
  open: 58.75,
}

export const chapters = [
  { start: beats.start, inspect: 1.9 },
  { start: beats.mode - 0.7, inspect: beats.files + 0.76 },
  { start: beats.list, inspect: beats.overview + 1 },
  { start: beats.documents, inspect: beats.section + 1 },
  { start: beats.ask, inspect: beats.run - 0.35 },
  { start: beats.run, inspect: beats.analysis + 1 },
  { start: beats.collapse, inspect: beats.collapse + 1.4 },
  { start: beats.cite - 1, inspect: beats.open + 2.8 },
]

export type Target =
  | 'form'
  | 'name'
  | 'description'
  | 'permission'
  | 'mode'
  | 'drop'
  | 'files'
  | 'submit'
  | 'workspace'
  | 'overview'
  | 'total'
  | 'chart'
  | 'activity'
  | 'navigation'
  | 'documents'
  | 'ready'
  | 'file'
  | 'outline'
  | 'flow'
  | 'closeFlow'
  | 'closeFilters'
  | 'filters'
  | 'section'
  | 'summary'
  | 'segment'
  | 'count'
  | 'menu'
  | 'question'
  | 'input'
  | 'research'
  | 'run'
  | 'plan'
  | 'sources'
  | 'analysis'
  | 'collapse'
  | 'answer'
  | 'marker'
  | 'chunk'
  | 'open'
  | 'document'
  | 'passage'

function frame(on: Target, zoom: number, x = 0.5, y = 0.5): SceneShot<Target> {
  return { zoom, x: { on, at: x }, y: { on, at: y } }
}

export function createScript({
  language,
  answerZoom,
  submitX,
}: Recording): SceneScript<keyof typeof beats, Target> {
  return {
    beats,
    duration: beats.open + 4.8,
    path: [
      [0, { x: 0.58, y: 0.26 }],
      [0.35, 'name'],
      [0.68, 'name'],
      [1.02, 'description'],
      [1.52, 'description'],
      [2.02, 'permission'],
      [beats.mode - 0.14, 'mode'],
      [beats.mode + 0.16, 'mode'],
      [beats.pick - 0.08, 'drop'],
      [beats.files, 'drop'],
      [beats.files + 0.71, 'files'],
      [beats.files + 1.05, 'files'],
      [beats.submit - 0.2, 'submit'],
      [beats.submit, 'submit'],
      [beats.overview - 0.3, 'overview'],
      [beats.overview + 0.28, 'overview'],
      [beats.overview + 1.55, 'total'],
      [beats.overview + 2.12, 'total'],
      [beats.overview + 3.02, 'chart'],
      [beats.overview + 4.04, 'chart'],
      [beats.overview + 4.96, 'activity'],
      [beats.overview + 5.42, 'activity'],
      [beats.documents - 1.18, 'navigation'],
      [beats.documents - 0.3, 'documents'],
      [beats.documents + 0.1, 'documents'],
      [beats.documents + 0.86, 'ready'],
      [beats.documents + 1.26, 'ready'],
      [beats.detail - 0.35, 'file'],
      [beats.detail + 0.12, 'file'],
      [beats.flow - 0.33, 'flow'],
      [beats.flow + 0.17, 'flow'],
      [beats.flow + 1.1, { x: 0.68, y: 0.65 }],
      [beats.closeFlow - 0.22, 'closeFlow'],
      [beats.closeFlow + 0.04, 'closeFlow'],
      [beats.section - 0.27, 'section'],
      [beats.section + 0.45, 'section'],
      [beats.section + 1.55, 'summary'],
      [beats.filters - 0.3, 'filters'],
      [beats.filters + 0.15, 'filters'],
      [beats.filters + 1.08, 'segment'],
      [beats.closeFilters - 1.02, 'segment'],
      [beats.closeFilters - 0.25, 'closeFilters'],
      [beats.closeFilters, 'closeFilters'],
      [beats.closeFilters + 1.18, 'count'],
      [beats.ask - 1.86, 'count'],
      [beats.ask - 0.35, 'menu'],
      [beats.ask, 'menu'],
      [beats.ask + 0.8, 'input'],
      [beats.research - 1.05, 'input'],
      [beats.research - 0.25, 'research'],
      [beats.research + 0.35, 'research'],
      [beats.run - 0.23, 'run'],
      [beats.run + 0.35, 'run'],
      [beats.run + 1.17, 'plan'],
      [beats.sources - 0.4, 'plan'],
      [beats.sources + 0.55, 'sources'],
      [beats.analysis - 0.34, 'sources'],
      [beats.analysis + 0.58, 'analysis'],
      [beats.collapse - 1.48, 'analysis'],
      [beats.collapse - 0.3, 'collapse'],
      [beats.collapse + 0.15, 'collapse'],
      [beats.collapse + 1.2, { x: 0.07, y: 0.49 }],
      [beats.cite - 2.1, { x: 0.07, y: 0.76 }],
      [beats.cite - 0.32, 'marker'],
      [beats.cite + 0.12, 'marker'],
      [beats.cite + 1.05, 'chunk'],
      [beats.cite + 2.05, 'chunk'],
      [beats.open - 0.32, 'open'],
      [beats.open + 0.1, 'open'],
      [beats.open + 1.1, 'document'],
      [beats.open + 2.3, 'passage'],
    ],
    shots: [
      [0, frame('form', 3.12)],
      [2, frame('mode', 3.26, 0.087, 0.63)],
      [beats.mode + 0.18, frame('drop', 3.13, 0.5, language === 'zh' ? 0.29 : 0.33)],
      [beats.files + 1.08, frame('submit', 3.22, submitX / 628, 0.83)],
      [beats.submit, frame('overview', 1.29, 0.08, 0.34)],
      [beats.overview, frame('workspace', 1)],
      [beats.overview + 1.14, frame('total', 2.08, 0.475, 0.4)],
      [beats.overview + 2.35, frame('chart', 1.96, 0.66, 0.42)],
      [beats.overview + 4.16, frame('activity', 2.23, 0.61, 0.46)],
      [beats.documents - 1.63, frame('documents', 1.92, 0.2, 0.57)],
      [beats.documents + 0.07, frame('file', 1.96, 0.23, 0.48)],
      [beats.detail, frame('workspace', 1)],
      [beats.detail + 1.09, frame('flow', 2.55, 0.16, 0.49)],
      [beats.flow, frame('workspace', 1)],
      [beats.closeFlow, frame('outline', 1.82, 0.476, 0.55)],
      [beats.section + 1.23, frame('summary', 2.73, 0.21, 0.22)],
      [beats.filters, frame('workspace', 1)],
      [beats.closeFilters, frame('outline', 1.82, 0.476, 0.55)],
      [beats.closeFilters + 0.87, frame('count', 3.38, 0.414, 0.47)],
      [beats.ask - 1.58, frame('menu', 1.78, 0.16, 0.6)],
      [beats.ask + 0.08, frame('question', 2.68)],
      [beats.research - 0.89, frame('research', 3.43, 0.56, 0.47)],
      [beats.research + 0.35, frame('question', 2.73, 0.5, 0.51)],
      [beats.run + 0.08, frame('plan', 2.46, 0.08, 0.32)],
      [beats.sources, frame('sources', 2.54, 0.08, 0.44)],
      [beats.analysis, frame('analysis', 2.53, 0.08, 0.64)],
      [beats.collapse - 1.4, frame('plan', 2.48, 0.08, 0.4)],
      [beats.collapse, frame('answer', answerZoom)],
      [
        beats.cite - 1.05,
        frame('marker', 2.64, language === 'en' ? 0.74 : language === 'ja' ? 0.26 : 0.36, 0.68),
      ],
      [
        beats.cite,
        frame('chunk', language === 'zh' ? 2.36 : 2.5, 0.08, language === 'zh' ? 0.104 : 0.19),
      ],
      [beats.cite + 2.12, frame('open', 2.56, 0.89, 0.81)],
      [beats.open, frame('document', 1.82, 0.52, 0.59)],
      [beats.open + 1.48, frame('passage', 3, 0.04, 0.27)],
    ],
  }
}
