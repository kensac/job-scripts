import { BASE_PATH } from '@/lib/base-path'

/**
 * Pre-paint theme resolution for the job apps, inlined by both layouts so
 * the resolved attribute exists before the first painted frame (no flash
 * of the wrong theme). Mirrors the RailShell toggle's logic exactly:
 * localStorage 'rampx-theme' is 'light' | 'dark' | absent-means-system,
 * and the html attribute always holds the RESOLVED theme.
 *
 * It also sets `data-x-rail` from the app's rail key (the same key RailShell
 * writes), and the rail width and content padding are CSS on that
 * attribute. Read in an effect, an expanded rail painted collapsed and then
 * slid every page 152px sideways on each full load.
 */
export const THEME_INIT_SCRIPT = `(function(){try{var t=localStorage.getItem('rampx-theme');var d=t==='dark'||(t!=='light'&&matchMedia('(prefers-color-scheme: dark)').matches);var h=document.documentElement;h.dataset.xTheme=d?'dark':'light';var k=location.pathname.indexOf(${JSON.stringify(`${BASE_PATH}/admin`)})===0?'job-scripts:rail':'job-tracker:rail';h.dataset.xRail=localStorage.getItem(k)==='1'?'1':'0'}catch(e){}})()`
