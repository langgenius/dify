import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'
import { PluginIdentityArtwork } from '@/app/components/plugins/marketplace/plugin-identity-icon'

type DatasourceIconProps = {
  size?: 'xs' | 'sm' | 'md'
  className?: string
  iconUrl?: string
}

const ICON_CONTAINER_CLASSNAME_SIZE_MAP: Record<string, string> = {
  xs: 'w-4 h-4 rounded-[5px]',
  sm: 'w-5 h-5 rounded-md',
  md: 'w-6 h-6 rounded-lg',
}

const DatasourceIcon: FC<DatasourceIconProps> = ({ size = 'sm', className, iconUrl }) => {
  return (
    <div
      className={cn(
        'flex shrink-0 items-center justify-center shadow-none',
        ICON_CONTAINER_CLASSNAME_SIZE_MAP[size],
        className,
      )}
    >
      <PluginIdentityArtwork
        size={size === 'sm' ? 20 : size === 'xs' ? 16 : 24}
        className="shrink-0 rounded-md"
        src={iconUrl}
        category="datasource"
      />
    </div>
  )
}

export default memo(DatasourceIcon)
