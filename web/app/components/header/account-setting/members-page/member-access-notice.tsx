import { Button } from '@langgenius/dify-ui/button'
import { useQueryState } from 'nuqs'
import { Trans, useTranslation } from 'react-i18next'
import {
  pricingQueryParamName,
  pricingQueryParser,
} from '@/app/components/billing/pricing/query-params'

export function MemberAccessNotice({ canUpgrade }: { canUpgrade: boolean }) {
  const { t } = useTranslation(['workspaceMembers', 'billing'])
  const [pricing, setPricing] = useQueryState(pricingQueryParamName, pricingQueryParser)

  return (
    <div className="flex items-start gap-2 ps-2 pb-5 text-text-tertiary">
      <span aria-hidden className="i-ri-information-line size-4 shrink-0" />
      <p className="min-w-0 system-sm-regular wrap-break-word">
        {t(($) => $['members.accessLimited'], { ns: 'workspaceMembers' })}{' '}
        {canUpgrade ? (
          <Trans
            ns="workspaceMembers"
            i18nKey={($) => $['members.accessLimitRecovery']}
            components={{
              upgrade: (
                <Button
                  variant="ghost"
                  className="inline h-auto rounded-xs p-0 whitespace-normal text-inherit [font:inherit] hover:bg-transparent hover:underline"
                  onClick={() => {
                    if (pricing !== 'open') void setPricing('open')
                  }}
                />
              ),
            }}
          />
        ) : (
          t(($) => $['planLimit.contactWorkspaceAdmin'], { ns: 'billing' })
        )}
      </p>
    </div>
  )
}
