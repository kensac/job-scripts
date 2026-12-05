import {
  localViewStore,
  remoteViewStore,
  type ViewStore,
} from '@/lib/saved-views'
import { createView, deleteView, listViews, updateView } from './client'

/**
 * The tracker's store: the account's /user/views rows (one default per
 * page, applied on load). A page that cannot reach /user/views keeps its
 * views in the browser, never in user_settings prefs. Pages pass this one.
 */
export const trackerViewStore: ViewStore = remoteViewStore(
  {
    list: listViews,
    create: (page, body) => createView(page, body),
    update: (id, patch) => updateView(id, patch),
    remove: deleteView,
  },
  localViewStore,
)
