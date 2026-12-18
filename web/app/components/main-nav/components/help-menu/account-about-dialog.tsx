'use client'
import type { DeploymentEdition } from '@dify/contracts/api/console/system-features/types.gen'
import type { DialogProps } from '@langgenius/dify-ui/dialog'
import type { LangGeniusVersionInfo } from '@/context/app-context-types'
import { buttonVariants } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import dayjs from 'dayjs'
import { useTranslation } from 'react-i18next'
import { DifyLogo } from '@/app/components/base/logo/dify-logo'
import Link from '@/next/link'

type AccountAboutDialogProps = Required<Pick<DialogProps, 'open' | 'onOpenChange'>> & {
  langGeniusVersionInfo: LangGeniusVersionInfo
  deploymentEdition: DeploymentEdition
}

export default function AccountAboutDialog({
  open,
  onOpenChange,
  langGeniusVersionInfo,
  deploymentEdition,
}: AccountAboutDialogProps) {
  const { t } = useTranslation(['common'])
  const isLatest = langGeniusVersionInfo.current_version === langGeniusVersionInfo.latest_version
  const isNonCloudEdition = deploymentEdition === 'COMMUNITY' || deploymentEdition === 'ENTERPRISE'

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="sr-only">
            {t(($) => $['userProfile.about'], { ns: 'common' })}
          </DialogTitle>
          <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
        </DialogHeader>
        <DialogBody className="flex flex-col items-center gap-4">
          <DifyLogo alt="Dify" size="large" className="mx-auto" />

          <div className="text-center system-xs-regular text-text-tertiary">
            Version {langGeniusVersionInfo.current_version}
          </div>
          <div className="flex flex-col items-center gap-2 text-center system-xs-regular text-text-secondary">
            <div>©{dayjs().year()} LangGenius, Inc., Contributors.</div>
            <div className="text-text-accent">
              {isNonCloudEdition && (
                <Link
                  href="https://github.com/langgenius/dify/blob/main/LICENSE"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="rounded-sm focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                >
                  Open Source License
                </Link>
              )}
              {deploymentEdition === 'CLOUD' && (
                <>
                  <Link
                    href="https://dify.ai/privacy"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="rounded-sm focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                  >
                    Privacy Policy
                  </Link>
                  ,&nbsp;
                  <Link
                    href="https://dify.ai/terms"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="rounded-sm focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                  >
                    Terms of Service
                  </Link>
                </>
              )}
            </div>
          </div>
        </DialogBody>
        <DialogFooter>
          <div className="me-auto min-w-0 system-xs-medium text-text-tertiary">
            {isLatest
              ? t(($) => $['about.latestAvailable'], {
                  ns: 'common',
                  version: langGeniusVersionInfo.latest_version,
                })
              : t(($) => $['about.nowAvailable'], {
                  ns: 'common',
                  version: langGeniusVersionInfo.latest_version,
                })}
          </div>
          <Link
            href="https://github.com/langgenius/dify/releases"
            target="_blank"
            rel="noopener noreferrer"
            className={buttonVariants({ size: 'sm' })}
          >
            {t(($) => $['about.changeLog'], { ns: 'common' })}
          </Link>
          {!isLatest && deploymentEdition === 'CLOUD' && (
            <Link
              href={langGeniusVersionInfo.release_notes}
              target="_blank"
              rel="noopener noreferrer"
              className={buttonVariants({ variant: 'primary', size: 'sm' })}
            >
              {t(($) => $['about.updateNow'], { ns: 'common' })}
            </Link>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
