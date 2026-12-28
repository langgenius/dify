import { createTimeline, isFinished } from '../timeline'

let frames: Map<number, FrameRequestCallback>
let nextId: number

beforeEach(() => {
  frames = new Map()
  nextId = 0
  vi.spyOn(window, 'requestAnimationFrame').mockImplementation((callback) => {
    nextId += 1
    frames.set(nextId, callback)
    return nextId
  })
  vi.spyOn(window, 'cancelAnimationFrame').mockImplementation((id) => {
    frames.delete(id)
  })
  vi.spyOn(performance, 'now').mockReturnValue(0)
})

const nextFrame = (now: number) => {
  const pending = [...frames.values()]
  frames.clear()
  pending.forEach((callback) => callback(now))
}

it('picks up where it was after a long gap between frames, such as a hidden tab', () => {
  const timeline = createTimeline(10)
  timeline.play()

  nextFrame(15_000)

  expect(timeline.getState()).toMatchObject({ seconds: expect.closeTo(0.1), playing: true })
})

it('stops at the end and does not play again until restarted', () => {
  const timeline = createTimeline(10)
  timeline.play()

  timeline.skip()
  timeline.play()
  expect(timeline.getState()).toMatchObject({ seconds: 10, playing: false })
  expect(isFinished(timeline.getState())).toBe(true)

  timeline.restart()
  expect(timeline.getState()).toMatchObject({ seconds: 0, playing: true })
})

it('holds its time while paused', () => {
  const timeline = createTimeline(10)
  timeline.play()
  nextFrame(50)
  const paused = timeline.getState().seconds
  expect(paused).toBeGreaterThan(0)

  timeline.pause()
  nextFrame(5_000)

  expect(timeline.getState()).toMatchObject({ seconds: paused, playing: false })
})

it('notifies subscribers once per change and not after they unsubscribe', () => {
  const timeline = createTimeline(10)
  const listener = vi.fn()
  const unsubscribe = timeline.subscribe(listener)

  timeline.play()
  nextFrame(50)
  expect(listener).toHaveBeenCalledTimes(2)

  timeline.pause()
  timeline.pause()
  expect(listener).toHaveBeenCalledTimes(3)

  unsubscribe()
  timeline.play()
  expect(listener).toHaveBeenCalledTimes(3)
})

it('wraps to the start and keeps playing when looping', () => {
  const timeline = createTimeline(1, { loop: true })
  timeline.play()

  nextFrame(80)
  nextFrame(160)
  expect(timeline.getState().seconds).toBeCloseTo(0.16)
  for (let now = 240; now <= 1200; now += 80) nextFrame(now)

  expect(timeline.getState().seconds).toBeCloseTo(0.2)
  expect(timeline.getState().playing).toBe(true)
})

it('stops at the end when not looping', () => {
  const timeline = createTimeline(0.2)
  timeline.play()

  for (let now = 80; now <= 400; now += 80) nextFrame(now)

  expect(timeline.getState()).toEqual({ seconds: 0.2, duration: 0.2, playing: false })
})

it('replays from the start when a skipped loop plays again', () => {
  const timeline = createTimeline(1, { loop: true })
  timeline.skip()
  expect(timeline.getState()).toEqual({ seconds: 1, duration: 1, playing: false })

  timeline.play()
  nextFrame(80)

  expect(timeline.getState().seconds).toBeCloseTo(0.08)
  expect(timeline.getState().playing).toBe(true)
})

it('seeks within its duration and keeps playing from there', () => {
  const timeline = createTimeline(1)
  timeline.seek(2)
  expect(timeline.getState()).toEqual({ seconds: 1, duration: 1, playing: false })

  timeline.seek(0.5)
  timeline.play()
  nextFrame(80)

  expect(timeline.getState().seconds).toBeCloseTo(0.58)
  expect(timeline.getState().playing).toBe(true)
})
