'use client'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { getEducationCheckout, useBillingRedirect } from './use-billing-redirect'

export function useEducationDiscount() {
  const { t } = useTranslation(['billing'])
  const isCurrentWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const { pendingAction, redirect } = useBillingRedirect<'education'>()

  const handleEducationDiscount = async () => {
    if (!isCurrentWorkspaceManager) {
      toast.error(t(($) => $.buyPermissionDeniedTip, { ns: 'billing' }))
      return
    }
    await redirect('education', getEducationCheckout)
  }

  return {
    handleEducationDiscount,
    isEducationDiscountLoading: pendingAction !== null,
  }
}
