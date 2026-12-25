import { isContactsImPlatformEnabled as isEnabled } from '../feature-flag'

export const isContactsImPlatformEnabled = (imCentrallyManaged: boolean) =>
  isEnabled(imCentrallyManaged)
