import type { RefObject } from 'react'
import type { Dependency, Plugin, PluginCategoryEnum, PluginManifestInMarket } from '../../types'
import { Dialog, DialogClose, DialogContent, DialogTitle } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { InstallStep } from '../../types'
import Installed from '../base/installed'
import useHideLogic from '../hooks/use-hide-logic'
import useRefreshPluginList from '../hooks/use-refresh-plugin-list'
import ReadyToInstallBundle from '../install-bundle/ready-to-install'
import Install from './steps/install'

const i18nPrefix = 'installModal'

type InstallFromMarketplaceProps = {
  open?: boolean
  uniqueIdentifier: string
  manifest: PluginManifestInMarket | Plugin
  isBundle?: boolean
  dependencies?: Dependency[]
  installContextCategory?: PluginCategoryEnum
  onSuccess: () => void
  onClose: () => void
}

const InstallFromMarketplace = ({
  open = true,
  uniqueIdentifier,
  manifest,
  isBundle,
  dependencies,
  installContextCategory,
  onSuccess,
  onClose,
}: InstallFromMarketplaceProps) => {
  const { popupRef, foldAnimInto, foldIntoTaskTrigger, setIsInstalling, handleStartToInstall } =
    useHideLogic(onClose)

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) foldAnimInto()
      }}
    >
      <InstallFromMarketplaceDialogContent
        popupRef={popupRef}
        uniqueIdentifier={uniqueIdentifier}
        manifest={manifest}
        isBundle={isBundle}
        dependencies={dependencies}
        installContextCategory={installContextCategory}
        onSuccess={onSuccess}
        onClose={onClose}
        foldIntoTaskTrigger={foldIntoTaskTrigger}
        setIsInstalling={setIsInstalling}
        handleStartToInstall={handleStartToInstall}
      />
    </Dialog>
  )
}

type InstallFromMarketplaceContentProps = Omit<InstallFromMarketplaceProps, 'open'> & {
  foldIntoTaskTrigger: () => Promise<void>
  setIsInstalling: (installing: boolean) => void
  handleStartToInstall: () => void
}

/** The installer without its `Dialog` root, for an owner that opens it from its own root. */
export function InstallFromMarketplaceDialogContent({
  popupRef,
  ...props
}: InstallFromMarketplaceContentProps & { popupRef: RefObject<HTMLDivElement | null> }) {
  return (
    <DialogContent ref={popupRef} className="max-h-[calc(100dvh-3rem)] w-140">
      <InstallFromMarketplaceContent {...props} />
    </DialogContent>
  )
}

function InstallFromMarketplaceContent({
  uniqueIdentifier,
  manifest,
  isBundle,
  dependencies,
  installContextCategory,
  onSuccess,
  onClose,
  foldIntoTaskTrigger,
  setIsInstalling,
  handleStartToInstall,
}: InstallFromMarketplaceContentProps) {
  const { t } = useTranslation(['common', 'plugin'])
  // readyToInstall -> check installed -> installed/failed
  const [step, setStep] = useState<InstallStep>(InstallStep.readyToInstall)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const { refreshPluginList } = useRefreshPluginList()

  useEffect(() => () => setIsInstalling(false), [setIsInstalling])

  const getTitle = useCallback(() => {
    if (isBundle && step === InstallStep.installed)
      return t(($) => $[`${i18nPrefix}.installedSuccessfully`], { ns: 'plugin' })
    if (step === InstallStep.installed)
      return t(($) => $[`${i18nPrefix}.installedSuccessfully`], { ns: 'plugin' })
    if (step === InstallStep.installFailed)
      return t(($) => $[`${i18nPrefix}.installFailed`], { ns: 'plugin' })
    return t(($) => $[`${i18nPrefix}.installPlugin`], { ns: 'plugin' })
  }, [isBundle, step, t])

  const handleInstalled = useCallback(
    (notRefresh?: boolean) => {
      setStep(InstallStep.installed)
      if (!notRefresh) refreshPluginList(manifest)
      setIsInstalling(false)
    },
    [manifest, refreshPluginList, setIsInstalling],
  )

  const handleFailed = useCallback(
    (errorMsg?: string) => {
      setStep(InstallStep.installFailed)
      setIsInstalling(false)
      if (errorMsg) setErrorMsg(errorMsg)
    },
    [setIsInstalling],
  )

  const completedSteps: InstallStep[] = [InstallStep.installed, InstallStep.installFailed]

  return (
    <>
      <div className="flex shrink-0 items-start gap-2 self-stretch ps-6 pe-14 pt-6 pb-3">
        <DialogTitle>{getTitle()}</DialogTitle>
      </div>
      {isBundle ? (
        <ReadyToInstallBundle
          step={step}
          onStepChange={setStep}
          onStartToInstall={handleStartToInstall}
          setIsInstalling={setIsInstalling}
          onClose={onClose}
          allPlugins={dependencies!}
          isFromMarketPlace
        />
      ) : (
        <>
          {step === InstallStep.readyToInstall && (
            <Install
              uniqueIdentifier={uniqueIdentifier}
              payload={manifest}
              onCancel={onClose}
              onInstalled={handleInstalled}
              onFailed={handleFailed}
              onStartToInstall={handleStartToInstall}
              onTaskStarted={foldIntoTaskTrigger}
            />
          )}
          {completedSteps.includes(step) && (
            <Installed
              payload={manifest}
              isMarketPayload
              isFailed={step === InstallStep.installFailed}
              errMsg={errorMsg}
              installContextCategory={installContextCategory}
              onCancel={onSuccess}
            />
          )}
        </>
      )}
      <DialogClose
        render={
          <IconButton
            aria-label={t(($) => $['operation.close'], { ns: 'common' })}
            size="lg"
            className="absolute inset-e-6 top-6"
          >
            <span aria-hidden className="i-ri-close-line size-4" />
          </IconButton>
        }
      />
    </>
  )
}

export default InstallFromMarketplace
