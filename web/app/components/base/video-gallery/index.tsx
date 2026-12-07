import { memo } from 'react'
import VideoPlayer from './VideoPlayer'

type Props = {
  srcs: string[]
}

const VideoGallery = ({ srcs }: Props) => {
  const validSrcs = srcs.filter((src) => src)
  if (validSrcs.length === 0) return null

  return (
    <div className="my-3" data-testid="video-gallery-container">
      <VideoPlayer srcs={validSrcs} />
    </div>
  )
}

export default memo(VideoGallery)
