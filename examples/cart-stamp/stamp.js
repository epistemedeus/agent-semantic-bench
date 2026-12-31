// One shared classic asset. Legacy startup defaults to the stable product container.
// A theme embed may supply its own container selector.
;(() => {
  const selector = document.currentScript.dataset.scope || '#counter'
  const bound = window.boundStampContainers ??= new WeakSet()
  function bind() {
    for (const container of document.querySelectorAll(selector)) {
      if (bound.has(container)) continue
      bound.add(container)
      container.addEventListener('submit', function engrave(event) {
        const field = event.target.querySelector('#mark')
        if (!field) return
        event.preventDefault()
        addLine(event.target, {Stamp:field.value.trim().toUpperCase()})
      })
    }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded',bind)
  else bind()
})()
