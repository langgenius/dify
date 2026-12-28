/** A waypoint on a timed path: at `seconds` the path reaches `stop`. */
export type Waypoint<Stop> = readonly [seconds: number, stop: Stop]

/** Starts and ends slowly; a camera cut or a cursor carried across a scene. */
export const easeInOut = (p: number) => (p < 0.5 ? 4 * p * p * p : 1 - (-2 * p + 2) ** 3 / 2)

/** Starts fast and settles slowly, like a hand moving a pointer. */
export const easeOut = (p: number) => 1 - (1 - p) ** 4

/**
 * Where a path is at `seconds`: the stop it last reached, the next one, and the eased progress
 * between them. Before the first waypoint and after the last, it rests on the nearest stop.
 */
export function pathAt<Stop>(
  path: readonly Waypoint<Stop>[],
  seconds: number,
  ease: (p: number) => number,
) {
  const next = path.findIndex(([at]) => at > seconds)
  if (next <= 0) {
    const [, stop] = path[next === 0 ? 0 : path.length - 1]!
    return { from: stop, to: stop, progress: 1 }
  }
  const [fromAt, from] = path[next - 1]!
  const [toAt, to] = path[next]!
  return { from, to, progress: ease((seconds - fromAt) / (toAt - fromAt)) }
}
