import fs from 'node:fs'
import path from 'node:path'
import { runInNewContext } from 'node:vm'

const html = fs.readFileSync(path.resolve(import.meta.dirname, '../../index.html'), 'utf8')
const root = document.documentElement

/** Runs the inline script of `index.html` on its own head, as a browser does before the app loads. */
function openDocument() {
  const { head } = new DOMParser().parseFromString(html, 'text/html')
  const script = head.querySelector('script:not([src])')!.textContent
  document.head.innerHTML = head.innerHTML
  runInNewContext(script, { document, localStorage, window })
  return {
    title: document.title,
    icon: document.querySelector('link[rel="icon"]')?.getAttribute('href'),
  }
}

describe('the browser tab before the app starts', () => {
  beforeEach(() => {
    localStorage.clear()
    delete root.dataset.startupMark
    delete root.dataset.appUnavailable
    root.dataset.basePath = '/base'
  })

  it.each([
    { name: 'on the first visit', mark: null },
    { name: 'on a white-label deployment', mark: 'none' },
  ])('shows no brand $name', ({ mark }) => {
    if (mark) localStorage.setItem('startup-mark', mark)

    expect(openDocument()).toEqual({ title: '', icon: 'data:,' })
  })

  it('shows the Dify brand when the last visit found it', () => {
    localStorage.setItem('startup-mark', 'dify')

    expect(openDocument()).toEqual({ title: 'Dify', icon: '/base/favicon.ico' })
  })

  it('shows the Dify brand on the page for unavailable apps', () => {
    root.dataset.appUnavailable = '1'

    expect(openDocument()).toEqual({ title: 'Dify', icon: '/base/favicon.ico' })
  })
})
