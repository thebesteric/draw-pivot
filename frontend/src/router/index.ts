import { createRouter, createWebHistory } from 'vue-router'
import { useAuth } from '../stores/auth'
import ProjectLayout from '../layouts/ProjectLayout.vue'
import LoginView from '../views/LoginView.vue'
import ProjectsView from '../views/ProjectsView.vue'
import ProjectDetailView from '../views/ProjectDetailView.vue'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', component: LoginView },
    {
      path: '/', component: ProjectLayout, redirect: '/projects',
      children: [
        { path: 'projects', name: 'projects', component: ProjectsView },
        { path: 'my-fonts', name: 'my-fonts', component: () => import('../views/MyFontsView.vue') },
        { path: 'projects/:projectId', name: 'project', component: ProjectDetailView },
        { path: 'admin/approvals', redirect: '/admin' },
        { path: 'admin/:section(users|roles|resources|fonts)?', name: 'admin', component: () => import('../views/AdminView.vue') },
        { path: 'users', redirect: '/admin' },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/projects' },
  ],
  /** 浏览器回退时恢复原滚动位置，切换项目时从页首开始。 */
  scrollBehavior(to, from, saved) {
    if (saved) return saved
    if (to.path !== from.path) return { top: 0 }
  },
})

/** 页面刷新后恢复用户资料，受保护的页面只在认证通过后挂载。 */
router.beforeEach(async (to) => {
  const auth = useAuth()
  if (to.path === '/login') return auth.user ? '/projects' : true
  // 每次进入管理页面重新获取授权，以反映其他管理员的最新变更。
  if (!auth.user || to.name === 'admin') {
    try {
      await auth.restore()
    } catch {
      return '/login'
    }
  }
  if (to.name === 'admin' && !auth.user?.is_admin) return '/projects'
})
