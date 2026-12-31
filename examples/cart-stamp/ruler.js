// An unrelated entry in the legacy list, used to detect an overbroad cut.
;(() => {
  function tally() {
    const field = document.querySelector('#mark')
    document.querySelector('#ruler').textContent = (field.maxLength - field.value.length) + ' left'
  }
  document.addEventListener('input',tally)
  tally()
})()
