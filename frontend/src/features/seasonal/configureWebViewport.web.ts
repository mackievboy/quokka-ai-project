// Keep the web app inside the actual mobile viewport; preserve browser zoom.
export function configureWebViewport() {
  if (typeof document === 'undefined') return
  let viewport = document.querySelector<HTMLMetaElement>('meta[name="viewport"]')
  if (!viewport) { viewport = document.createElement('meta'); viewport.name = 'viewport'; document.head.appendChild(viewport) }
  viewport.content = 'width=device-width, initial-scale=1, viewport-fit=cover'
  if (document.getElementById('trucksekwon-mobile-viewport')) return
  const style = document.createElement('style')
  style.id = 'trucksekwon-mobile-viewport'
  style.textContent = 'html,body{margin:0;width:100%;height:100%;overflow:hidden} #root{width:100%;height:100%;min-height:0;overflow:hidden} @supports(height:100dvh){#root{height:100dvh}}'
  document.head.appendChild(style)
}
