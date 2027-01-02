// @vitest-environment node

import { easeInOut, easeOut, pathAt } from '../path'

const path = [
  [1, 'a'],
  [2, 'b'],
  [2, 'b'],
  [4, 'c'],
] as const

const linear = (p: number) => p

it('rests on the first stop before the path starts and the last after it ends', () => {
  expect(pathAt(path, 0, linear)).toEqual({ from: 'a', to: 'a', progress: 1 })
  expect(pathAt(path, 9, linear)).toEqual({ from: 'c', to: 'c', progress: 1 })
})

it('travels between the stop last reached and the next one', () => {
  expect(pathAt(path, 1.5, linear)).toEqual({ from: 'a', to: 'b', progress: 0.5 })
  expect(pathAt(path, 3, linear)).toEqual({ from: 'b', to: 'c', progress: 0.5 })
})

it('eases the progress with the given curve', () => {
  expect(pathAt(path, 1.5, easeOut).progress).toBeCloseTo(easeOut(0.5))
  expect(easeInOut(0)).toBe(0)
  expect(easeInOut(0.5)).toBe(0.5)
  expect(easeInOut(1)).toBe(1)
  expect(easeOut(0.5)).toBeGreaterThan(0.5)
})
