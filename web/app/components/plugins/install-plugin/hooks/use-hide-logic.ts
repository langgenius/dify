import { useEffect, useState } from 'react'
import createFoldAnimInto from './create-fold-anim-into'

const useHideLogic = (onClose: () => void) => {
  const [controller] = useState(() => createFoldAnimInto(onClose))
  useEffect(() => controller.setOnClose(onClose), [controller, onClose])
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
