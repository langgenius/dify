import { fireEvent, render, screen } from '@testing-library/react'
import FileThumb from '../index'

describe('FileThumb', () => {
  it('reports the file when its image fails to load', () => {
    const onError = vi.fn()
    const file = {
      name: 'photo.png',
      mimeType: 'image/png',
      extension: '.png',
      size: 2048,
      sourceUrl: 'https://example.com/photo.png',
    }
    render(<FileThumb file={file} onError={onError} />)
    fireEvent.error(screen.getByAltText('photo.png'))
    expect(onError).toHaveBeenCalledExactlyOnceWith(file)
  })
})
