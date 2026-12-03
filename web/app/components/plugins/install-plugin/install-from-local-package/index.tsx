'use client'
import type { Dependency, PluginCategoryEnum, PluginDeclaration } from '../../types'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import * as React from 'react'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import useGetIcon from '@/app/components/plugins/install-plugin/base/use-get-icon'
import { InstallStep } from '../../types'
import useHideLogic from '../hooks/use-hide-logic'
import ReadyToInstallBundle from '../install-bundle/ready-to-install'
import ReadyToInstallPackage from './ready-to-install'
import Uploading from './steps/uploading'

const i18nPrefix = 'installModal'

type InstallFromLocalPackageProps = {
  open?: boolean
  file: File
  installContextCategory?: PluginCategoryEnum
  onSuccess: () => void
  onClose: () => void
}

const InstallFromLocalPackage: React.FC<InstallFromLocalPackageProps> = ({
  open = true,
  file,
  installContextCategory,
  onClose,
}) => {
  const { popupRef, foldAnimInto, setIsInstalling, handleStartToInstall } = useHideLogic(onClose)

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) foldAnimInto()
      }}
    >
      <DialogContent
        backdropProps={{ forceRender: true }}
        ref={popupRef}
        className="max-h-[calc(100dvh-3rem)] w-140"
      >
        <InstallFromLocalPackageContent
          file={file}
          installContextCategory={installContextCategory}
          setIsInstalling={setIsInstalling}
          handleStartToInstall={handleStartToInstall}
          onClose={onClose}
        />
      </DialogContent>
    </Dialog>
  )
}

function InstallFromLocalPackageContent({
  file,
  installContextCategory,
  setIsInstalling,
  handleStartToInstall,
  onClose,
}: {
  file: File
  installContextCategory?: PluginCategoryEnum
  setIsInstalling: (installing: boolean) => void
  handleStartToInstall: () => void
  onClose: () => void
}) {
  const { t } = useTranslation(['common', 'plugin'])
  // uploading -> !uploadFailed -> readyToInstall -> installed/failed
  const [step, setStep] = useState<InstallStep>(InstallStep.uploading)
  const [uniqueIdentifier, setUniqueIdentifier] = useState<string | null>(null)
  const [manifest, setManifest] = useState<PluginDeclaration | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const isBundle = file.name.endsWith('.difybndl')
  const [dependencies, setDependencies] = useState<Dependency[]>([])

  React.useEffect(() => () => setIsInstalling(false), [setIsInstalling])

  const getTitle = useCallback(() => {
    if (step === InstallStep.uploadFailed)
      return t(($) => $[`${i18nPrefix}.uploadFailed`], { ns: 'plugin' })
    if (isBundle && step === InstallStep.installed)
      return t(($) => $[`${i18nPrefix}.installedSuccessfully`], { ns: 'plugin' })
    if (step === InstallStep.installed)
      return t(($) => $[`${i18nPrefix}.installedSuccessfully`], { ns: 'plugin' })
    if (step === InstallStep.installFailed)
      return t(($) => $[`${i18nPrefix}.installFailed`], { ns: 'plugin' })

    return t(($) => $[`${i18nPrefix}.installPlugin`], { ns: 'plugin' })
  }, [isBundle, step, t])

  const { getIconUrl } = useGetIcon()

  const handlePackageUploaded = useCallback(
    (result: { uniqueIdentifier: string; manifest: PluginDeclaration }) => {
      const { manifest, uniqueIdentifier } = result
      const icon = getIconUrl(manifest.icon)
      const iconDark = manifest.icon_dark ? getIconUrl(manifest.icon_dark) : undefined
      setUniqueIdentifier(uniqueIdentifier)
      setManifest({
        ...manifest,
        icon,
        icon_dark: iconDark,
      })
      setStep(InstallStep.readyToInstall)
    },
    [getIconUrl],
  )

  const handleBundleUploaded = useCallback((result: Dependency[]) => {
    setDependencies(result)
    setStep(InstallStep.readyToInstall)
  }, [])

  const handleUploadFail = useCallback((errorMsg: string) => {
    setErrorMsg(errorMsg)
    setStep(InstallStep.uploadFailed)
  }, [])

  return (
    <>
      <DialogHeader>
        <DialogTitle>{getTitle()}</DialogTitle>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      {step === InstallStep.uploading && (
        <Uploading
          isBundle={isBundle}
          file={file}
          onCancel={onClose}
          onPackageUploaded={handlePackageUploaded}
          onBundleUploaded={handleBundleUploaded}
          onFailed={handleUploadFail}
        />
      )}
      {isBundle ? (
        <ReadyToInstallBundle
          step={step}
          onStepChange={setStep}
          onStartToInstall={handleStartToInstall}
          setIsInstalling={setIsInstalling}
          onClose={onClose}
          allPlugins={dependencies}
        />
      ) : (
        <ReadyToInstallPackage
          step={step}
          onStepChange={setStep}
          onStartToInstall={handleStartToInstall}
          setIsInstalling={setIsInstalling}
          onClose={onClose}
          uniqueIdentifier={uniqueIdentifier}
          manifest={manifest}
          errorMsg={errorMsg}
          installContextCategory={installContextCategory}
          onError={setErrorMsg}
        />
      )}
    </>
  )
}

export default InstallFromLocalPackage
