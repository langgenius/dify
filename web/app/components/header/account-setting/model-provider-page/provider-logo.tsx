import type { ModelProviderQuotaGetPaid } from '@/types/model-provider'
import { cn } from '@langgenius/dify-ui/cn'
import { providerLogoMap } from './utils'

export function ProviderLogo({
  provider,
  size,
}: {
  provider: ModelProviderQuotaGetPaid
  size: 20 | 24
}) {
  const logo = providerLogoMap[provider]
  return (
    <span
      aria-hidden
      className={cn(
        'relative inline-flex shrink-0 overflow-hidden rounded-md',
        !('imageUrl' in logo) &&
          'after:pointer-events-none after:absolute after:inset-0 after:rounded-[inherit] after:shadow-[inset_0_0_0_0.5px_var(--color-effects-icon-border)]',
        size === 20 ? 'size-5' : 'size-6',
      )}
    >
      {'imageUrl' in logo ? (
        <img alt="" src={logo.imageUrl} className="size-full object-contain" />
      ) : (
        <span className={cn(logo.iconClassName, 'size-full')} />
      )}
    </span>
  )
}
