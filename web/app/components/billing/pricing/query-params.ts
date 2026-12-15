import { parseAsStringLiteral } from 'nuqs'
import { createQueryGroup } from 'nuqs-jotai'

export const pricingQueryParamName = 'pricing'

export const pricingQueryParser = parseAsStringLiteral(['open'])

export const pricingQueryGroup = createQueryGroup({ [pricingQueryParamName]: pricingQueryParser })
