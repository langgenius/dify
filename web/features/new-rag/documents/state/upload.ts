import { atom } from 'jotai'
import { subscriptionDowngradePreview } from '@/features/subscription-downgrade/preview-config'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { documentCanWriteAtom } from './runtime'

export const documentUploadingAtom = atom(false)

// TODO(subscription-downgrade-preview): Remove this override when the API provides the upload restriction.
export const documentUploadPreviewRestrictedAtom = atom(
  (get) => subscriptionDowngradePreview.enabled && get(deploymentEditionAtom) === 'CLOUD',
)

export function documentUploadAvailability(canWrite: boolean, uploadAvailable: boolean) {
  return {
    canUpload: canWrite && uploadAvailable,
    restrictionReasonId: uploadAvailable
      ? canWrite
        ? undefined
        : 'documents-readonly-reason'
      : 'documents-upload-unavailable',
  }
}

export const documentReadOnlyReasonIdAtom = atom((get) =>
  get(documentCanWriteAtom) ? undefined : 'documents-readonly-reason',
)
