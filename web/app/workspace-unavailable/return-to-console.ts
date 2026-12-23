import { basePath } from '@/utils/var'

export function returnToConsole() {
  // The current workspace may have changed in another tab or during recovery.
  location.replace(`${basePath}/`)
}
