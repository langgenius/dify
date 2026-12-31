import type { AvatarProps } from '@langgenius/dify-ui/avatar'
import type { ImageIconInputValue } from '@/app/components/base/icon-picker/image-input'
import type { ImageFile } from '@/types/app'
import { Alert, AlertTitle } from '@langgenius/dify-ui/alert'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Separator } from '@langgenius/dify-ui/separator'
import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ImageIconInput } from '@/app/components/base/icon-picker/image-input'
import { useLocalFileUploader } from '@/app/components/base/image-uploader/hooks'
import { toast } from '@/app/notifications'
import { DISABLE_UPLOAD_IMAGE_AS_ICON } from '@/config'
import { consoleQuery } from '@/service/console'
import { getAvatarInitial } from '@/utils/avatar'
import { getErrorMessage } from '@/utils/error-message'
import { createAvatarImageFile, createCroppedAvatarImage } from './avatar-image'

type AvatarWithEditProps = {
  avatar: string | null
  name: string
  size?: AvatarProps['size']
}

const AvatarWithEdit = ({ avatar, name, size }: AvatarWithEditProps) => {
  const { t } = useTranslation(['app', 'common'])
  const { mutateAsync: updateProfile } = useMutation(
    consoleQuery.account.profile.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  const [inputImageInfo, setInputImageInfo] = useState<ImageIconInputValue | null>(null)
  const [isShowAvatarPicker, setIsShowAvatarPicker] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [cropError, setCropError] = useState<string | null>(null)
  const [isShowDeleteConfirm, setIsShowDeleteConfirm] = useState(false)

  const canDeleteAvatar = !!avatar

  const handleSaveAvatar = async (uploadedFileId: string) => {
    try {
      await updateProfile({ body: { avatar: uploadedFileId } })
      setIsShowAvatarPicker(false)
    } catch (e) {
      toast.error(getErrorMessage(e))
    }
  }

  const handleDeleteAvatar = async () => {
    try {
      await updateProfile({ body: { avatar: '' } })
      setIsShowDeleteConfirm(false)
    } catch (e) {
      toast.error(getErrorMessage(e))
    }
  }

  const handleDeleteAvatarClick = () => {
    setIsShowAvatarPicker(false)
    setIsShowDeleteConfirm(true)
  }

  const { handleLocalFileUpload } = useLocalFileUploader({
    limit: 3,
    disabled: false,
    onUpload: (imageFile: ImageFile) => {
      if (imageFile.progress === 100 && imageFile.fileId) {
        setUploading(false)
        setInputImageInfo(null)
        void handleSaveAvatar(imageFile.fileId)
      }

      // Error
      if (imageFile.progress === -1) setUploading(false)
    },
  })

  const handleSelect = async () => {
    if (!inputImageInfo) return
    setUploading(true)
    setCropError(null)
    if ('file' in inputImageInfo) {
      handleLocalFileUpload(inputImageInfo.file)
      return
    }
    try {
      const blob = await createCroppedAvatarImage(
        inputImageInfo.url,
        inputImageInfo.area,
        inputImageInfo.fileName,
      )
      const file = createAvatarImageFile(blob, inputImageInfo.fileName)
      handleLocalFileUpload(file)
    } catch (e) {
      // Cropping rejects when the bitmap cannot be decoded or canvas.toBlob yields
      // nothing. Without this the picker stays in its loading state for good.
      setUploading(false)
      setCropError(getErrorMessage(e) || t(($) => $['api.actionFailed'], { ns: 'common' }))
    }
  }

  if (DISABLE_UPLOAD_IMAGE_AS_ICON) {
    return (
      <Avatar size={size} aria-hidden="true">
        <AvatarFallback>{getAvatarInitial(name)}</AvatarFallback>
        <AvatarImage src={avatar || undefined} alt="" />
      </Avatar>
    )
  }

  return (
    <>
      <div>
        <button
          type="button"
          aria-label={t(($) => $['avatar.editAction'], { ns: 'common' })}
          className="group relative inline-flex overflow-hidden rounded-full border-none bg-transparent p-0 outline-hidden hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-hover focus-visible:outline-solid active:opacity-80"
          onClick={() => {
            setInputImageInfo(null)
            setCropError(null)
            setIsShowAvatarPicker(true)
          }}
        >
          <Avatar size={size} aria-hidden="true">
            <AvatarFallback>{getAvatarInitial(name)}</AvatarFallback>
            <AvatarImage src={avatar || undefined} alt="" />
          </Avatar>
          <span className="pointer-events-none absolute inset-0 flex items-center justify-center rounded-full bg-black/50 text-white opacity-0 group-hover:opacity-100 motion-safe:transition-opacity">
            <span aria-hidden="true" className="i-ri-pencil-line size-5" />
          </span>
        </button>
      </div>

      <Dialog
        open={isShowAvatarPicker}
        onOpenChange={(open) => {
          if (open) return
          setCropError(null)
          setIsShowAvatarPicker(false)
        }}
      >
        <DialogContent className="w-90.5">
          <DialogTitle className="sr-only">
            {t(($) => $['avatar.editAction'], { ns: 'common' })}
          </DialogTitle>
          <ImageIconInput
            onChange={(image) => {
              setInputImageInfo(image)
              setCropError(null)
            }}
            cropShape="round"
          />
          <Separator decorative className="m-0 h-[0.5px]" />

          {cropError && (
            <Alert type="error" className="mx-3 mt-3">
              <AlertTitle>{cropError}</AlertTitle>
            </Alert>
          )}

          <div className="flex w-full items-center justify-center gap-2 p-3">
            {canDeleteAvatar && (
              <Button tone="destructive" className="shrink-0" onClick={handleDeleteAvatarClick}>
                {t(($) => $['operation.delete'], { ns: 'common' })}
              </Button>
            )}
            <Button className="min-w-0 flex-1" onClick={() => setIsShowAvatarPicker(false)}>
              {t(($) => $['iconPicker.cancel'], { ns: 'app' })}
            </Button>

            <Button
              variant="primary"
              className="min-w-0 flex-1"
              disabled={!inputImageInfo}
              loading={uploading}
              onClick={() => void handleSelect()}
            >
              {t(($) => $['iconPicker.ok'], { ns: 'app' })}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      <Dialog
        open={isShowDeleteConfirm}
        onOpenChange={(open) => !open && setIsShowDeleteConfirm(false)}
      >
        <DialogContent className="w-90.5">
          <DialogHeader>
            <DialogTitle>{t(($) => $['avatar.deleteTitle'], { ns: 'common' })}</DialogTitle>
          </DialogHeader>
          <DialogBody>
            <p className="text-text-secondary">
              {t(($) => $['avatar.deleteDescription'], { ns: 'common' })}
            </p>
          </DialogBody>
          <DialogFooter>
            <Button className="w-full" onClick={() => setIsShowDeleteConfirm(false)}>
              {t(($) => $['operation.cancel'], { ns: 'common' })}
            </Button>

            <Button
              variant="primary"
              tone="destructive"
              className="w-full"
              onClick={() => void handleDeleteAvatar()}
            >
              {t(($) => $['operation.delete'], { ns: 'common' })}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

export default AvatarWithEdit
