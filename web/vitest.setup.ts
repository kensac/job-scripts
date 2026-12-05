// jsdom does not implement scrollIntoView, and the job kit's panels and
// menus call it whenever the active row changes. Stub it once for every
// jsdom test so a component test does not have to know that. Node-environment
// tests have no HTMLElement and skip this.
if (
  typeof HTMLElement !== 'undefined' &&
  !HTMLElement.prototype.scrollIntoView
) {
  HTMLElement.prototype.scrollIntoView = () => {}
}
