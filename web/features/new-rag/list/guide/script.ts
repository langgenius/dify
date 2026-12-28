import type { SceneScript, SceneShot } from '@/app/components/base/quick-guide/scene-context'

export const progress = (elapsed: number, duration: number) =>
  Math.min(1, Math.max(0, elapsed / duration))

export const organize = { section: 1.75 }
export const add = { mode: 2, pick: 3.1, files: 3.42, submit: 5.8 }
export const research = { run: 1, collapse: 3.05, cite: 4.55, open: 6.15 }

export type Target =
  | 'count'
  | 'section'
  | 'summary'
  | 'workspace'
  | 'passage'
  | 'mode'
  | 'drop'
  | 'files'
  | 'submit'
  | 'research'
  | 'run'
  | 'plan'
  | 'analysis'
  | 'collapse'
  | 'marker'
  | 'open'

// Keep the whole content pane visible, including the page title and the right column.
const workspaceShot: SceneShot<Target> = {
  zoom: 1.24,
  x: { on: 'workspace', at: 0 },
  y: { on: 'workspace', at: 0 },
}

export const scripts = {
  organize: {
    duration: 6,
    beats: organize,
    path: [
      [0, { x: 0.67, y: 0.55 }],
      [0.5, 'count'],
      [1, 'count'],
      [organize.section, 'section'],
      [2.45, 'section'],
      [3.1, 'summary'],
      [4.25, 'summary'],
      [5.05, 'passage'],
    ],
    shots: [
      [0, { zoom: 1 }],
      [1.25, workspaceShot],
    ],
  },
  add: {
    duration: 6.6,
    beats: add,
    path: [
      [0, { x: 0.28, y: 0.25 }],
      [0.65, { x: 0.24, y: 0.57 }],
      [add.mode, 'mode'],
      [2.35, 'mode'],
      [add.pick, 'drop'],
      [3.6, 'drop'],
      [4.2, 'files'],
      [4.9, 'files'],
      [add.submit, 'submit'],
    ],
    shots: [[0, { zoom: 1 }]],
  },
  research: {
    duration: 8,
    beats: research,
    path: [
      [0, 'research'],
      [0.48, 'research'],
      [research.run, 'run'],
      [1.5, 'plan'],
      [2.35, 'analysis'],
      [research.collapse, 'collapse'],
      [3.45, 'collapse'],
      [4.3, 'marker'],
      [research.cite, 'marker'],
      [5, 'marker'],
      [research.open, 'open'],
      [6.9, 'passage'],
    ],
    shots: [
      [0, { zoom: 1 }],
      [research.run, workspaceShot],
    ],
  },
} satisfies Record<string, SceneScript<string, Target>>
