import { Meter, MeterIndicator, MeterLabel, MeterTrack } from '@langgenius/dify-ui/meter'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useQueryState } from 'nuqs'
import { Trans, useTranslation } from 'react-i18next'
import { HostedCreditsDebtNotice } from '@/app/components/billing/hosted-credits/debt-notice'
import {
  pricingQueryParamName,
  pricingQueryParser,
} from '@/app/components/billing/pricing/query-params'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { formatNumber } from '@/utils/format'
import { useTrialCredits } from '../use-trial-credits'

type CreditsExhaustedAlertProps = {
  hasApiKeyFallback: boolean
  credits?: number
  totalCredits?: number
}

export default function CreditsExhaustedAlert({
  hasApiKeyFallback,
  credits: creditsOverride,
  totalCredits: totalCreditsOverride,
}: CreditsExhaustedAlertProps) {
  const { t } = useTranslation(['billing', 'modelProvider'])
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const [, setPricing] = useQueryState(pricingQueryParamName, pricingQueryParser)
  const trialCredits = useTrialCredits()
  const meteredBalance = trialCredits.meteredBalance
  const credits = creditsOverride ?? trialCredits.credits
  const totalCredits = totalCreditsOverride ?? trialCredits.totalCredits

  const titleKey = hasApiKeyFallback
    ? 'modelProvider.card.creditsExhaustedFallback'
    : 'modelProvider.card.creditsExhaustedMessage'
  const descriptionKey = hasApiKeyFallback
    ? 'modelProvider.card.creditsExhaustedFallbackDescription'
    : 'modelProvider.card.creditsExhaustedDescription'

  const usedCredits = totalCredits - credits
  const hasTotal = totalCredits > 0
  const meterValue = hasTotal ? Math.min(usedCredits, totalCredits) : 1
  const meterMax = hasTotal ? totalCredits : 1

  return (
    <div className="mx-2 mt-0.5 mb-1 rounded-lg bg-background-section-burn p-3">
      <div className="flex flex-col gap-1">
        <div className="system-sm-medium text-text-primary">
          {meteredBalance
            ? t(($) => $['hostedCredits.insufficient'], { ns: 'billing' })
            : t(($) => $[titleKey], { ns: 'modelProvider' })}
        </div>
        <div className="system-xs-regular text-text-tertiary">
          <Trans
            i18nKey={($) => $[descriptionKey]}
            ns="modelProvider"
            components={{
              upgradeLink:
                deploymentEdition === 'CLOUD' ? (
                  <button
                    type="button"
                    className="border-0 bg-transparent p-0 text-start system-xs-medium text-text-accent"
                    onClick={() => setPricing('open')}
                  />
                ) : (
                  <span />
                ),
            }}
          />
        </div>
      </div>
      {meteredBalance ? (
        <div className="mt-2 flex flex-col gap-1">
          <bdi dir="ltr" className="system-sm-medium text-text-primary">
            {meteredBalance.display_signed_balance}{' '}
            {t(($) => $['hostedCredits.title'], { ns: 'billing' })}
          </bdi>
          <HostedCreditsDebtNotice balance={meteredBalance} compact />
        </div>
      ) : (
        <Meter value={meterValue} max={meterMax} className="mt-3 flex flex-col gap-1">
          <div className="flex items-center justify-between">
            <MeterLabel className="system-xs-medium text-text-tertiary">
              {t(($) => $['modelProvider.card.usageLabel'], { ns: 'modelProvider' })}
            </MeterLabel>
            <div className="flex items-center gap-0.5 system-xs-regular text-text-tertiary">
              <span
                aria-hidden
                className="i-custom-vender-line-financeAndECommerce-credits-coin size-3"
              />
              <span>
                {formatNumber(usedCredits)}/{formatNumber(totalCredits)}
              </span>
            </div>
          </div>
          <MeterTrack className="bg-components-progress-error-bg">
            <MeterIndicator tone="error" />
          </MeterTrack>
        </Meter>
      )}
    </div>
  )
}
