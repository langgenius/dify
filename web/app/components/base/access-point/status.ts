export type AccessPointAvailability = 'available' | 'loading' | 'unavailable'
export type AccessPointStatus =
  | 'disabled'
  | 'inService'
  | 'loading'
  | 'paused'
  | 'unavailable'
  | 'unsupported'

export function getAccessPointStatus(
  availability: AccessPointAvailability,
  enabled: boolean,
  paused = false,
): AccessPointStatus {
  if (availability === 'loading') return 'loading'
  if (availability === 'unavailable') return 'unavailable'
  if (!enabled) return 'disabled'
  return paused ? 'paused' : 'inService'
}
