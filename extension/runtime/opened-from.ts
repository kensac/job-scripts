// The page this form was opened from, for the posting lookup when the
// form's own url names no posting (SmartRecruiters' oneclick-ui
// publication/<uuid>, Google's apply/<uuid>/role). A form reached by in-page
// routing (Google) still has the url the reader started on, which is the
// posting; a form reached by a real navigation (SmartRecruiters' "I'm
// interested") has the posting as its referrer. The API looks the form's own
// url up first, so this only ever decides a page that matched nothing.
//
// The routes that take it bound it (`opened_from`, ResolveBody in
// src/api/routers/apply.py), and one over the bound is a 422 for the whole
// request, which fails the fill over an optional hint. Cut, it still names
// the posting unless that sits past the bound, in the tail of a long query.
const OPENER_MAX = 2000;

export function createOpenedFrom(win: Window = window, doc: Document = document): () => string | null {
  const started = win.location.href;
  return () => {
    const here = win.location.href;
    const opener = started !== here ? started : doc.referrer;
    return opener && opener !== here ? opener.slice(0, OPENER_MAX) : null;
  };
}
