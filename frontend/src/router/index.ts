import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import PredictionView from '@/views/PredictionView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    // 诊断预测有专属的发起诊断/领取/复算工作台，静态路由优先于下方动态模块路由。
    { path: '/prediction', name: 'prediction', component: PredictionView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
