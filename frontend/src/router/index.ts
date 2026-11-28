import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import CharterSegmentView from '@/views/CharterSegmentView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/charter_segment', name: 'charter_segment', component: CharterSegmentView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
