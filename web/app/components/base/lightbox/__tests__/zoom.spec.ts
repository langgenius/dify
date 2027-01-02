// @vitest-environment node

import { getFitWidth, getMaxScale, getPresetScale, getWheelFactor, isStrip } from '../zoom'

const room = { width: 1000, height: 600 }

it('fits an image inside the room without enlarging a small one', () => {
  expect(getFitWidth({ width: 2000, height: 600 }, room)).toBe(1000)
  expect(getFitWidth({ width: 1200, height: 1200 }, room)).toBe(600)
  expect(getFitWidth({ width: 80, height: 40 }, room)).toBe(80)
})

it('widens a tall screenshot to a readable width and doubles other images', () => {
  const screenshot = { width: 800, height: 4000 }
  expect(getPresetScale(screenshot, room) * getFitWidth(screenshot, room)).toBeCloseTo(800)
  expect(getPresetScale({ width: 2000, height: 1000 }, room)).toBe(2)
})

it('lets large images reach twice their pixels and small ones still enlarge', () => {
  expect(getMaxScale({ width: 8000, height: 4000 }, 1000)).toBe(16)
  expect(getMaxScale({ width: 80, height: 40 }, 80)).toBe(4)
})

it('caps the zoom of one wheel event, whatever unit the device reports', () => {
  expect(getWheelFactor({ deltaY: -1000, deltaMode: 0 })).toBeCloseTo(Math.exp(0.3))
  expect(getWheelFactor({ deltaY: 3, deltaMode: 1 })).toBe(
    getWheelFactor({ deltaY: 1000, deltaMode: 0 }),
  )
  expect(getWheelFactor({ deltaY: 5, deltaMode: 0 })).toBeCloseTo(Math.exp(-0.05))
})

it('treats a long image as a strip only when the window has to shrink it', () => {
  expect(isStrip({ width: 800, height: 8000 }, 60)).toBe(true)
  expect(isStrip({ width: 10, height: 50 }, 10)).toBe(false)
  expect(isStrip({ width: 800, height: 1600 }, 300)).toBe(false)
})
