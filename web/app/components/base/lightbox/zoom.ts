import { clamp } from 'es-toolkit/math'

export type Point = { x: number; y: number }
export type Size = { width: number; height: number }

const TALL_RATIO = 1.8
const STRIP_RATIO = 4
const READABLE_WIDTH = 960
const LINE_HEIGHT = 16

export function getFitWidth(natural: Size, room: Size) {
  return Math.min(natural.width, room.width, (room.height * natural.width) / natural.height)
}

/** Small images still enlarge four times; large ones reach twice their own pixels. */
export function getMaxScale(natural: Size, fitWidth: number) {
  return Math.max(4, (natural.width * 2) / fitWidth)
}

/** The scale one click zooms to. A tall screenshot widens until its text is readable. */
export function getPresetScale(natural: Size, room: Size) {
  if (natural.height / natural.width <= TALL_RATIO) return 2
  const readableWidth = Math.min(natural.width, room.width, READABLE_WIDTH)
  return Math.max(2, readableWidth / getFitWidth(natural, room))
}

/** Fitted to the window, a strip is too thin to read or to click. */
export function isStrip(natural: Size, fitWidth: number) {
  return natural.height / natural.width > STRIP_RATIO && fitWidth < natural.width
}

export function getWheelFactor({ deltaY, deltaMode }: Pick<WheelEvent, 'deltaY' | 'deltaMode'>) {
  const pixels = deltaMode === 0 ? deltaY : deltaY * LINE_HEIGHT
  return Math.exp(-clamp(pixels, -30, 30) * 0.01)
}
