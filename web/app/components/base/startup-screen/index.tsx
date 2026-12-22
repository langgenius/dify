/** The letters of `public/logo/logo.svg`, split so that "if" can light up on its own. */
const LETTERS_D_Y = [
  'M5.66698 0.000940576H0V17.334H5.66698C12.667 17.334 14.667 13.334 14.667 8.66698C14.667 4 12.667 0 5.66698 0V0.000940576ZM5.73377 14.6679H3.20038V2.66792H5.73377C9.75823 2.66792 11.4666 4.64346 11.4666 8.66792C11.4666 12.6924 9.75823 14.6679 5.73377 14.6679Z',
  'M44.8335 5.3349L42.1665 14.0019L39.4995 5.3349H36.333L40.2013 16.5466C40.604 17.714 39.9229 18.6679 38.6886 18.6679H37.333V21.3349H39.3255C41.063 21.3349 42.6265 20.2361 43.2145 18.6011L48 5.3349H44.8335Z',
]
const LETTERS_IF = [
  'M21.2002 3.73454C22.5633 3.73454 23.0666 2.89917 23.0666 1.86812C23.0666 0.837081 22.5623 0.00170898 21.2002 0.00170898C19.838 0.00170898 19.3337 0.837081 19.3337 1.86812C19.3337 2.89917 19.838 3.73454 21.2002 3.73454Z',
  'M27.7336 4.13435V5.33473H24.6668V8.00171H27.7336V14.6687H22.6668V5.33567H15.9998V8.00265H19.7336V14.6696H15.3337V17.3366H35.3337V14.6696H30.6668V8.00265H35.3337V5.33567H30.6668V2.66869H35.3337V0.00170898H31.8671C29.5877 0.00170898 27.7336 1.8559 27.7336 4.13529V4.13435Z',
]

function Letters({ paths }: { paths: string[] }) {
  return (
    <svg viewBox="0 0 48 22">
      {paths.map((path) => (
        <path key={path} d={path} />
      ))}
    </svg>
  )
}

/**
 * The full screen before the app can show a page. It draws only surfaces the page really has, then
 * the Dify mark if the start takes longer than a second.
 *
 * The build renders this into `index.html`, with `startup-screen.css`, so it paints before any
 * script. It covers the page while `#root` is empty or holds a `data-app-loading` element; do not
 * render it from the app. It cannot use hooks, Tailwind classes or translations.
 */
export function StartupScreen() {
  return (
    <div id="startup-screen">
      <div id="startup-screen-sidebar" />
      <div id="startup-screen-content">
        <div id="startup-screen-mark" aria-hidden>
          <Letters paths={[...LETTERS_D_Y, ...LETTERS_IF]} />
          <Letters paths={LETTERS_IF} />
        </div>
        <div id="startup-screen-error" role="alert">
          <p />
          <button type="button" />
        </div>
      </div>
    </div>
  )
}
