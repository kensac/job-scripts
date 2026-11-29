// The page this form was opened from, for the posting lookup when the
// form's own url names no posting (SmartRecruiters' oneclick-ui
// publication/<uuid>, Google's apply/<uuid>/role). A form reached by in-page
// routing (Google) still has the url the reader started on, which is the
// posting; a form reached by a real navigation (SmartRecruiters' "I'm
// interested") has the posting as its referrer. The API looks the form's own
// url up first, so this only ever decides a page that matched nothing.
export function createOpenedFrom(win: Window = window, doc: Document = document): () => string | null {
  const started = win.location.href;
  return () => {
    const here = win.location.href;
    if (started !== here) return started;
    const referrer = doc.referrer;
    return referrer && referrer !== here ? referrer : null;
  };
}
