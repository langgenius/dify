import { createSessionStorageItem } from '@/utils/storage'

export const COUNT_DOWN_TIME_MS = 59000

const isTimestamp = (stored: unknown): stored is number =>
  typeof stored === 'number' && Number.isFinite(stored)

export const verificationCodeResendAtStorage = createSessionStorageItem(
  'verification-code-resend-at',
  {
    is: isTimestamp,
  },
)

export const startVerificationCodeCountdown = () => {
  verificationCodeResendAtStorage.set(Date.now() + COUNT_DOWN_TIME_MS)
}
