import type { ReactNode } from 'react'
import { HotkeysProvider } from '@tanstack/react-hotkeys'
import { act, render, screen } from '@testing-library/react'
import { ReactFlowProvider } from 'reactflow'
import { DemoStage } from '../demo-stage'

const canvas = vi.hoisted(() => ({ renders: 0 }))

vi.mock('@/app/components/workflow/workflow-preview', () => ({
  default: ({ children }: { children: ReactNode }) => {
    canvas.renders += 1
    return (
      <ReactFlowProvider>
        <div data-testid="canvas">{children}</div>
      </ReactFlowProvider>
    )
  },
}))

let frames: Map<number, FrameRequestCallback>
let nextId: number
let now: number

beforeEach(() => {
  canvas.renders = 0
  frames = new Map()
  nextId = 0
  now = 0
  vi.spyOn(window, 'requestAnimationFrame').mockImplementation((callback) => {
    nextId += 1
    frames.set(nextId, callback)
    return nextId
  })
  vi.spyOn(window, 'cancelAnimationFrame').mockImplementation((id) => {
    frames.delete(id)
  })
  vi.spyOn(performance, 'now').mockImplementation(() => now)
})

/** Advances playback in 50ms frames, each committed on its own like a real frame. */
const advance = (seconds: number) => {
  for (let elapsed = 0; elapsed < seconds; elapsed += 0.05) {
    now += 50
    const pending = [...frames.values()]
    frames.clear()
    act(() => pending.forEach((callback) => callback(now)))
  }
}

const renderStage = () =>
  render(
    <HotkeysProvider>
      <DemoStage playing endState={{ kind: 'enabled' }} onOutcome={vi.fn()} onExit={vi.fn()} />
    </HotkeysProvider>,
  )

it('plays without rendering the canvas again while the cursors and messages move', () => {
  renderStage()
  const log = screen.getByRole('log')
  const cursor = screen.getByTestId('canvas').querySelector<HTMLElement>('[style*="translate"]')!
  advance(0.5)
  const rendersWhilePlaying = canvas.renders
  const cursorBefore = cursor.style.translate
  expect(log.childElementCount).toBe(0)

  advance(5)

  expect(cursor.style.translate).not.toBe(cursorBefore)
  expect(log.childElementCount).toBe(1)
  expect(canvas.renders).toBe(rendersWhilePlaying)
})
