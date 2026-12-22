import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'

export const useDraftReplacedNotice = () => {
  const { t } = useTranslation()

  return useCallback(() => {
    toast.info(t(($) => $['collaboration.draftReplaced'], { ns: 'workflow' }))
  }, [t])
}
