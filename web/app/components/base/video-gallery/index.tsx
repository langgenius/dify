import type { FC } from 'react'
import { memo } from 'react'
import VideoPlayer from './VideoPlayer'

type Props = Readonly<{
  srcs: string[]
}>

const VideoGallery: FC<Props> = ({ srcs }) => {
  const validSrcs = srcs.filter((src) => src)
  if (validSrcs.length === 0) return null

  return (
    <div className="my-3" data-testid="video-gallery-container">
      <VideoPlayer srcs={validSrcs} />
    </div>
  )
}

export default memo(VideoGallery)
