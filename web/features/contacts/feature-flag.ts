import { ENABLE_HITL_IM } from '@/config'

export const isContactsManagementEnabled = () => ENABLE_HITL_IM

export const isContactsImPlatformEnabled = (imCentrallyManaged: boolean) =>
  ENABLE_HITL_IM && !imCentrallyManaged
