import { isContactsManagementEnabled as isEnabled } from '../feature-flag'

export const isContactsManagementEnabled = () => isEnabled()
