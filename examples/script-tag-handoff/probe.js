// For an isolated test document. Call once the expected widget has settled.
// The test harness supplies the selector and the facts about the setup.
// No network, storage, page edits, page text or merchant identifiers.
function samplePlacement(root, selector, mountId) {
  const slots = [...root.querySelectorAll('[id]')].filter(el => el.id === mountId);
  const nodes = [...root.querySelectorAll(selector)];
  const visible = nodes.filter(el => {
    const box = el.getBoundingClientRect();
    return box.width > 0 && box.height > 0 &&
      el.checkVisibility({opacityProperty: true, visibilityProperty: true});
  });
  return {
    slots: slots.length,
    widgets: nodes.length,
    visible: visible.length,
    inSlot: visible.filter(el => slots.some(slot => slot !== el && slot.contains(el))).length
  };
}
