import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { LightboxButton } from './button'
import { copyImage } from './image-file'

export function CopyImageAction({ src }: { src: string }) {
  const { t } = useTranslation(['common'])
  const [copiedSrc, setCopiedSrc] = useState<string | null>(null)
  const resetTimeout = useTimeout()
  const isCopied = copiedSrc === src
  const label = isCopied
    ? t(($) => $['operation.imageCopied'], { ns: 'common' })
    : t(($) => $['operation.copyImage'], { ns: 'common' })

  const handleCopy = async () => {
    try {
      await copyImage(src)
      setCopiedSrc(src)
      resetTimeout.start(2000, () => setCopiedSrc(null))
    } catch (error) {
      console.error('Failed to copy image:', error)
      toast.error(t(($) => $['operation.imageCopyFailed'], { ns: 'common' }))
    }
  }

  return (
    <Tooltip>
      <TooltipTrigger
        closeOnClick={false}
        render={
          <LightboxButton
            label={label}
            iconClassName={isCopied ? 'i-ri-check-line' : 'i-ri-file-copy-line'}
            onClick={() => void handleCopy()}
          />
        }
      />
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  )
}
