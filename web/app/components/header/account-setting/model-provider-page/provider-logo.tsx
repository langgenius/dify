import type { ModelProviderQuotaGetPaid } from '@/types/model-provider'
import { cn } from '@langgenius/dify-ui/cn'
import { providerLogoMap } from './utils'

// Next imports SVGs as static images, while Vite can supply a URL directly.
const imageSrc = (image: { src: string } | string) =>
  typeof image === 'string' ? image : image.src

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
        !('image' in logo) &&
          'after:pointer-events-none after:absolute after:inset-0 after:rounded-[inherit] after:shadow-[inset_0_0_0_0.5px_var(--color-effects-icon-border)]',
        size === 20 ? 'size-5' : 'size-6',
      )}
    >
      {'image' in logo ? (
        <img alt="" src={imageSrc(logo.image)} className="size-full object-contain" />
      ) : (
        <span className={cn(logo.iconClassName, 'size-full')} />
      )}
    </span>
  )
}
