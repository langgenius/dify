import { useEffect, useState } from 'react'
import { useStableCallback } from '@/hooks/use-stable-callback'
import createFoldAnimInto from './create-fold-anim-into'

const useHideLogic = (onClose: () => void) => {
  const handleClose = useStableCallback(onClose)
  const [controller] = useState(() => createFoldAnimInto(handleClose))
  useEffect(() => controller.clearCountDown, [controller])

  return {
    popupRef: controller.popupRef,
    foldAnimInto: controller.requestClose,
    foldIntoTaskTrigger: controller.foldIntoAnim,
    setIsInstalling: controller.setIsInstalling,
    handleStartToInstall: controller.startInstalling,
  }
}

export default useHideLogic
